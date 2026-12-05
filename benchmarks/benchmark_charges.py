"""Benchmark: SmartBill's PostgreSQL charge query vs pandas vs row-by-row Python.

    python benchmarks/benchmark_charges.py                    # 100k, 500k, 1M rows
    python benchmarks/benchmark_charges.py --sizes 1000000 8000000 --skip-rowwise-above 2000000

* The SQL is read from ``views.home_view`` at runtime, so it cannot drift from
  the app. Only the ORDER BY placeholder is filled in and the pagination is
  dropped, so the full result set is computed.
* Runs in a separate database (``smartbill_bench`` by default) that the script
  creates and fills with synthetic data - your real tables are never touched.
* Every run also checks that SQL and pandas agree on commission, FED and
  total for every company/product (parity check).

Connection settings come from the same POSTGRES_* environment variables as
Django (defaults: localhost:5432, postgres/post123).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ml import charges, config, synthetic  # noqa: E402

OUT = ROOT / "benchmarks"


def home_view_sql() -> str:
    """Extract the charge query from views.home_view's source code."""
    src = (ROOT / "smartbillapp" / "views.py").read_text(encoding="utf-8")
    body = src[src.index("def home_view("):src.index("def upload_file_view(")]
    base = re.search(r'query = """(.*?)"""', body, re.S).group(1)
    group = re.search(r'query \+= f"""\s*(GROUP BY.*?)ORDER BY', body, re.S).group(1)
    return f"{base}\n{group}\nORDER BY company_code ASC"


def connect(dbname):
    return psycopg2.connect(host=os.environ.get("POSTGRES_HOST", "localhost"),
                            port=os.environ.get("POSTGRES_PORT", "5432"),
                            user=os.environ.get("POSTGRES_USER", "postgres"),
                            password=os.environ.get("POSTGRES_PASSWORD", "post123"),
                            dbname=dbname)


def ensure_db(name):
    admin = connect(os.environ.get("POSTGRES_DB", "smartbill_db"))
    admin.autocommit = True
    with admin.cursor() as c:
        c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name])
        if not c.fetchone():
            c.execute(f'CREATE DATABASE "{name}"')
    admin.close()
    conn = connect(name)
    conn.autocommit = True
    with conn.cursor() as c:
        c.execute((ROOT / "docker" / "init.sql").read_text())
    return conn


def copy(cur, table, df):
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    cur.copy_expert(f"COPY {table} ({', '.join(df.columns)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')", buf)


def make_rows(base: pd.DataFrame, n: int, rng) -> pd.DataFrame:
    df = base.iloc[rng.integers(0, len(base), n)].reset_index(drop=True).copy()
    df["referemce_number"] = "BM" + pd.Series(np.arange(n), dtype=str).str.zfill(10)
    return df


def timed(fn, repeats):
    times, result = [], None
    for _ in range(repeats):
        t = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - t)
    return statistics.median(times), result


def _summary(results: list[dict]) -> str:
    """Describe the largest run from its own timings, so the text always matches the table."""
    r = max(results, key=lambda x: x["rows"])
    sql, pd_mem, pd_db = r["postgres_sql_s"], r["pandas_s"], r["pandas_incl_fetch_s"]
    text = f"At {r['rows']:,} rows: "
    text += (f"pandas on data already in memory is fastest ({pd_mem:.2f} s vs {sql:.2f} s for the SQL). "
             if pd_mem < sql else f"the SQL is fastest ({sql:.2f} s vs {pd_mem:.2f} s for in-memory pandas). ")
    text += (f"Counting the time to fetch the rows from PostgreSQL, pandas takes {pd_db:.2f} s, so the "
             f"in-database query is {pd_db / sql:.1f}x faster for data that lives in PostgreSQL. "
             if pd_db > sql else f"Including the fetch from PostgreSQL, pandas takes {pd_db:.2f} s. ")
    worst = max(x["max_abs_diff_pkr"] for x in results)
    return text + f"Largest SQL vs pandas difference on any company/product: PKR {worst:.2f}."


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="+", default=[100_000, 500_000, 1_000_000])
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--skip-rowwise-above", type=int, default=1_000_000)
    ap.add_argument("--db", default="smartbill_bench")
    a = ap.parse_args(argv)

    sql = home_view_sql()
    rng = np.random.default_rng(0)
    tx, _, details, branches = synthetic.generate(n_companies=150, months=2, anomaly_rate=0)
    tx = tx[config.UPLOAD_COLUMNS]

    conn = ensure_db(a.db)
    cur = conn.cursor()
    cur.execute("TRUNCATE branchdetails, paymentcompanydetails RESTART IDENTITY")
    copy(cur, "branchdetails", branches)
    copy(cur, "paymentcompanydetails", details)

    results = []
    for n in a.sizes:
        df = make_rows(tx, n, rng)
        cur.execute("TRUNCATE paymentTransactions RESTART IDENTITY")
        copy(cur, "paymentTransactions", df)
        cur.execute("ANALYZE")

        def run_sql():
            cur.execute(sql)
            return cur.fetchall()

        t_sql, rows = timed(run_sql, a.repeats)
        t_pd, pdres = timed(lambda: charges.monthly_charges(df, details, branches), a.repeats)
        def pandas_from_db():
            cur.execute(f"SELECT {', '.join(config.UPLOAD_COLUMNS)} FROM paymentTransactions")
            frame = pd.DataFrame(cur.fetchall(), columns=config.UPLOAD_COLUMNS)
            frame["amount"] = frame["amount"].astype(float)
            return charges.monthly_charges(frame, details, branches)

        t_pd_db, _ = timed(pandas_from_db, a.repeats)
        t_row = None
        if n <= a.skip_rowwise_above:
            t_row, _ = timed(lambda: charges.monthly_charges_rowwise(df, details, branches), 1)

        cols = ["company_code", "payment_mode", "sum_amount", "no_of_txn", "rate", "commission",
                "fed_rates", "fed_amount", "total_amount"]
        sq = pd.DataFrame(rows, columns=cols)
        m = sq.merge(pdres, on=["company_code", "payment_mode"], suffixes=("_sql", "_pd"))
        diff = max(float((m[f"{c}_sql"].astype(float) - m[f"{c}_pd"]).abs().max())
                   for c in ("commission", "fed_amount", "total_amount"))
        r = {"rows": n, "postgres_sql_s": round(t_sql, 3), "pandas_s": round(t_pd, 3), "pandas_incl_fetch_s": round(t_pd_db, 3),
             "rowwise_python_s": None if t_row is None else round(t_row, 2),
             "groups": len(sq), "max_abs_diff_pkr": round(diff, 4)}
        results.append(r)
        print(r)

    lines = ["# Charge calculation benchmark", "",
             f"Machine: {os.cpu_count()} CPUs; PostgreSQL query read verbatim from `views.home_view`. "
             f"Median of {a.repeats} runs (row-wise: 1 run). Synthetic data, 150 companies x 4 products.", "",
             "| Rows | PostgreSQL CTE/JOIN query | pandas, data already in memory | pandas incl. fetching rows from Postgres | Row-by-row Python | SQL vs pandas max diff |",
             "|---:|---:|---:|---:|---:|---:|"]
    for r in results:
        rw = "-" if r["rowwise_python_s"] is None else f"{r['rowwise_python_s']:.1f} s"
        lines.append(f"| {r['rows']:,} | {r['postgres_sql_s']:.2f} s | {r['pandas_s']:.2f} s | {r['pandas_incl_fetch_s']:.2f} s | {rw} | "
                     f"PKR {r['max_abs_diff_pkr']:.2f} |")
    lines += ["", "Row-by-row Python stands in for per-row spreadsheet formulas (look up the rate, compute "
              "the charge, accumulate).", "", _summary(results)]
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    (OUT / "results.json").write_text(json.dumps(results, indent=2))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
