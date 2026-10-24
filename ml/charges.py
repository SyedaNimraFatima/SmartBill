"""Python reference implementation of SmartBill's charge rules.

The production calculation lives in PostgreSQL (the CTE/JOIN query in
``views.home_view``) and is **not** replaced by this module. This module exists
for three reasons:

1. to unit-test the business rules in isolation (``tests/test_charges.py``);
2. to cross-check the SQL: ``tests/test_sql_parity.py`` asserts the SQL and
   this implementation agree to the paisa on synthetic data;
3. to benchmark the SQL against pandas and row-by-row processing
   (``benchmarks/benchmark_charges.py``).

Rules (mirroring the SQL CASE expression):

* ``not_fixed`` + ``dynamic``                     -> flat ``charges_per_transaction``
* ``fixed`` + ``per_transaction_or_percentage``   -> min(flat fee, amount x pct / 100)
* ``fixed`` + ``throughput_conditions``           -> slab 1 charge if amount <= slab 1
                                                     amount, otherwise slab 2 charge
* anything else                                   -> no charge (NULL, ignored by SUM)

FED (federal excise duty) = commission x branch ``fed_rates``; total = commission + FED.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

GROUP_COLS = ["company_code", "payment_mode"]


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def row_commission(amount, fixed, rate_type, cpt, pct, c1_amount, c1_charge, c2_charge):
    """Commission for a single transaction (scalar version, used in tests and
    the row-by-row benchmark)."""
    if fixed == "not_fixed" and rate_type == "dynamic":
        return cpt
    if fixed == "fixed" and rate_type == "per_transaction_or_percentage":
        return min(cpt, amount * pct / 100)
    if fixed == "fixed" and rate_type == "throughput_conditions":
        if amount is None:
            return 0.0
        return c1_charge if amount <= c1_amount else c2_charge
    return None


def transaction_charges(tx: pd.DataFrame, details: pd.DataFrame, branches: pd.DataFrame) -> pd.DataFrame:
    """Vectorised per-transaction commission / FED / total (LEFT JOINs like the SQL)."""
    df = tx.merge(details, how="left", left_on=["company_code", "payment_mode"],
                  right_on=["co_code", "products"], suffixes=("", "_cfg"))
    df = df.merge(branches[["branchcode", "fed_rates"]], how="left",
                  left_on="branch_code", right_on="branchcode")
    amt = _num(df["amount"])
    cpt = _num(df["charges_per_transaction"])
    pct = _num(df["charges_percentage"])
    c1a, c1c, c2c = (_num(df[c]) for c in ("condition_1_amount", "condition_1_charge", "condition_2_charge"))

    dyn = (df["fixed_or_not_fixed"] == "not_fixed") & (df["rate_type"] == "dynamic")
    ptp = (df["fixed_or_not_fixed"] == "fixed") & (df["rate_type"] == "per_transaction_or_percentage")
    thr = (df["fixed_or_not_fixed"] == "fixed") & (df["rate_type"] == "throughput_conditions")

    slab = np.where(amt <= c1a, c1c, np.where(amt > c1a, c2c, 0.0))
    commission = np.select([dyn, ptp, thr], [cpt, np.fmin(cpt, amt * pct / 100), slab], default=np.nan)
    df["commission"] = commission
    df["fed_amount"] = commission * _num(df["fed_rates"])
    df["total_amount"] = df["commission"] + df["fed_amount"]
    return df


def monthly_charges(tx: pd.DataFrame, details: pd.DataFrame, branches: pd.DataFrame) -> pd.DataFrame:
    """Same grain and columns as the home-page SQL (company x product)."""
    df = transaction_charges(tx, details, branches)
    df["amount_num"] = _num(df["amount"])
    out = df.groupby(GROUP_COLS, dropna=False).agg(
        sum_amount=("amount_num", "sum"),
        no_of_txn=("referemce_number", "count"),
        commission=("commission", "sum"),
        fed_rates=("fed_rates", "first"),
        fed_amount=("fed_amount", "sum"),
        total_amount=("total_amount", "sum"),
    ).reset_index()
    for c in ("sum_amount", "commission", "fed_amount", "total_amount"):
        out[c] = out[c].round(2)
    return out


def monthly_charges_rowwise(tx: pd.DataFrame, details: pd.DataFrame, branches: pd.DataFrame) -> dict:
    """Deliberately naive row-by-row loop - a stand-in for per-row spreadsheet
    formulas / VLOOKUPs. Used only as the slow baseline in the benchmark."""
    cfg = {(r.co_code, r.products): r for r in details.itertuples(index=False)}
    fed = dict(zip(branches["branchcode"], branches["fed_rates"]))
    totals: dict = {}
    for r in tx.itertuples(index=False):
        c = cfg.get((r.company_code, r.payment_mode))
        if c is None:
            continue
        com = row_commission(float(r.amount), c.fixed_or_not_fixed, c.rate_type,
                             c.charges_per_transaction, c.charges_percentage,
                             c.condition_1_amount, c.condition_1_charge, c.condition_2_charge)
        if com is None:
            continue
        f = com * float(fed.get(c.branch_code, 0) or 0)
        key = (r.company_code, r.payment_mode)
        acc = totals.setdefault(key, [0.0, 0.0, 0.0])
        acc[0] += com
        acc[1] += f
        acc[2] += com + f
    return totals
