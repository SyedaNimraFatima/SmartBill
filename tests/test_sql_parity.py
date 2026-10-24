"""The production SQL (read verbatim from views.home_view) must agree with
ml.charges on every company/product. Needs a reachable PostgreSQL (the same
POSTGRES_* settings as Django); skipped otherwise. Uses its own database
`smartbill_test`, never the application database."""
import numpy as np
import pandas as pd
import pytest

psycopg2 = pytest.importorskip("psycopg2")

from benchmarks import benchmark_charges as bc  # noqa: E402
from ml import charges, config  # noqa: E402


@pytest.fixture(scope="module")
def db():
    try:
        conn = bc.ensure_db("smartbill_test")
    except psycopg2.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    yield conn
    conn.close()


def test_sql_is_extracted_from_view():
    sql = bc.home_view_sql()
    assert "FROM public.paymentTransactions AS a" in sql
    assert "GROUP BY a.company_code, a.payment_mode" in sql


def test_sql_matches_python_reference(db, small_data):
    tx, _, details, branches = small_data
    tx = tx[config.UPLOAD_COLUMNS]
    cur = db.cursor()
    cur.execute("TRUNCATE branchdetails, paymentcompanydetails, paymentTransactions RESTART IDENTITY")
    bc.copy(cur, "branchdetails", branches)
    bc.copy(cur, "paymentcompanydetails", details)
    bc.copy(cur, "paymentTransactions", tx)
    cur.execute(bc.home_view_sql())
    cols = ["company_code", "payment_mode", "sum_amount", "no_of_txn", "rate", "commission",
            "fed_rates", "fed_amount", "total_amount"]
    sql = pd.DataFrame(cur.fetchall(), columns=cols)
    ref = charges.monthly_charges(tx, details, branches)
    m = sql.merge(ref, on=["company_code", "payment_mode"], suffixes=("_sql", "_py"))
    assert len(m) == len(sql) == len(ref)
    assert (m["no_of_txn_sql"] == m["no_of_txn_py"]).all()
    for c in ("sum_amount", "commission", "fed_amount", "total_amount"):
        np.testing.assert_allclose(m[f"{c}_sql"].astype(float), m[f"{c}_py"], atol=0.011)
