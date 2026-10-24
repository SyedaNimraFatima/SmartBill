"""Unit tests for the charge rules (mirrors the CASE logic in views.home_view)."""
import math

import pandas as pd
import pytest

from ml.charges import monthly_charges, row_commission, transaction_charges


@pytest.mark.parametrize("amount, expected", [
    (10_000, 10.0),     # 0.1% of 10,000 = 10  < flat 25  -> 10
    (25_000, 25.0),     # equal                           -> 25
    (100_000, 25.0),    # 0.1% = 100 > flat 25            -> capped at 25
])
def test_per_transaction_or_percentage_takes_the_lower(amount, expected):
    assert row_commission(amount, "fixed", "per_transaction_or_percentage", 25, 0.1, None, None, None) == expected


@pytest.mark.parametrize("amount, expected", [
    (49_999, 50), (50_000, 50),   # <= slab boundary -> slab 1
    (50_000.01, 100), (2_000_000, 100),
])
def test_throughput_slabs_boundary_is_inclusive(amount, expected):
    assert row_commission(amount, "fixed", "throughput_conditions", None, None, 50_000, 50, 100) == expected


def test_dynamic_rate_is_flat_regardless_of_amount():
    for amt in (1, 1_000, 10_000_000):
        assert row_commission(amt, "not_fixed", "dynamic", 150, None, None, None, None) == 150


def test_unknown_rate_type_yields_no_charge():
    assert row_commission(1_000, "fixed", "something_else", 10, 1, None, None, None) is None


def _frames():
    tx = pd.DataFrame({
        "company_code": ["A", "A", "A", "B", "B", "C"],
        "payment_mode": ["IBFT", "IBFT", "COC", "BCHQ", "BCHQ", "IBFT"],
        "amount": [10_000, 100_000, 60_000, 5, 5_000_000, 1_000],
        "referemce_number": list("123456"),
    })
    details = pd.DataFrame([
        dict(co_code="A", products="IBFT", branch_code="01", fixed_or_not_fixed="fixed",
             rate_type="per_transaction_or_percentage", charges_per_transaction=25, charges_percentage=0.1,
             condition_1_amount=None, condition_1_charge=None, condition_2_charge=None),
        dict(co_code="A", products="COC", branch_code="01", fixed_or_not_fixed="fixed",
             rate_type="throughput_conditions", charges_per_transaction=None, charges_percentage=None,
             condition_1_amount=50_000, condition_1_charge=50, condition_2_charge=100),
        dict(co_code="B", products="BCHQ", branch_code="02", fixed_or_not_fixed="not_fixed",
             rate_type="dynamic", charges_per_transaction=150, charges_percentage=None,
             condition_1_amount=None, condition_1_charge=None, condition_2_charge=None),
    ])  # company C has no config -> LEFT JOIN gives no charge
    branches = pd.DataFrame({"branchcode": ["01", "02"], "fed_rates": [0.16, 0.15]})
    return tx, details, branches


def test_vectorised_matches_hand_calculation():
    out = monthly_charges(*_frames()).set_index(["company_code", "payment_mode"])
    # A/IBFT: min(25, 10) + min(25, 100) = 35 ; FED 16%
    assert out.loc[("A", "IBFT"), "commission"] == pytest.approx(35.0)
    assert out.loc[("A", "IBFT"), "fed_amount"] == pytest.approx(5.6)
    assert out.loc[("A", "IBFT"), "total_amount"] == pytest.approx(40.6)
    assert out.loc[("A", "COC"), "commission"] == pytest.approx(100.0)       # 60k > 50k slab
    assert out.loc[("B", "BCHQ"), "total_amount"] == pytest.approx(345.0)    # 2 x 150 x 1.15
    assert out.loc[("C", "IBFT"), "no_of_txn"] == 1
    assert out.loc[("C", "IBFT"), "commission"] == 0                       # SUM of NULLs


def test_vectorised_matches_scalar_rule_row_by_row():
    df = transaction_charges(*_frames())
    for r in df.itertuples():
        if not isinstance(r.fixed_or_not_fixed, str):
            assert math.isnan(r.commission)
            continue
        expected = row_commission(r.amount, r.fixed_or_not_fixed, r.rate_type, r.charges_per_transaction,
                                  r.charges_percentage, r.condition_1_amount, r.condition_1_charge,
                                  r.condition_2_charge)
        assert r.commission == pytest.approx(expected)
