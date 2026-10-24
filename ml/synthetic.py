"""Synthetic transaction generator for SmartBill.

Real billing data is confidential, so this module produces a realistic,
fully fictional dataset in exactly the format the monthly upload expects
(``config.UPLOAD_COLUMNS``) plus the two configuration tables the charge SQL
joins against (``paymentcompanydetails`` and ``branchdetails``).

What makes it realistic enough to be useful for ML:

* five latent customer *personas* (payroll disbursers, cash-heavy retailers,
  corporate cheque users, occasional users, fast-growing digital users), each
  with its own product mix, ticket size, trend and intra-month pattern;
* calendar effects seen in Pakistani cash management: weekend dips,
  month-end salary peaks, a pre-Eid surge and Eid holiday trough, and a
  June fiscal-year-end push for corporates;
* labelled anomalies (amount spikes, transaction bursts, unusual products)
  injected at a low rate, so anomaly detectors can be evaluated against a
  known ground truth.

The persona and anomaly labels are written to separate columns/files and are
*never* used as model inputs - only for evaluation.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config

PRODUCT_INFO = {
    "IBFT": ("P01", "Inter Bank Fund Transfer"),
    "COC": ("P02", "Cash on Counter"),
    "BCHQ": ("P03", "Banker Cheque / Pay Order"),
    "CHEQUE OUTSOURCING": ("P04", "Cheque Outsourcing"),
}
# log-mean ticket size per product (PKR)  ~ 30k, 60k, 270k, 160k
PRODUCT_LOG_AMOUNT = np.array([10.3, 11.0, 12.5, 12.0])


@dataclass(frozen=True)
class Persona:
    name: str
    weight: float                 # share of companies
    mix: tuple                    # Dirichlet centre over PRODUCTS
    log_monthly_txn: float        # log of typical monthly transaction count
    amount_shift: float           # added to product log-amount
    trend: float                  # monthly log growth
    month_end_boost: float        # extra weight on salary days
    eid_boost: float              # extra weight on the 7 days before Eid
    june_boost: float             # fiscal-year-end multiplier
    p_active_month: float         # chance the company transacts at all in a month


PERSONAS = [
    Persona("Payroll disburser", 0.20, (0.86, 0.04, 0.07, 0.03), 7.0, 0.0, 0.010, 3.5, 0.6, 1.05, 1.0),
    Persona("Cash-heavy retail", 0.25, (0.12, 0.78, 0.05, 0.05), 6.3, -0.2, 0.004, 0.2, 1.4, 1.00, 1.0),
    Persona("Corporate cheque user", 0.15, (0.12, 0.04, 0.46, 0.38), 4.3, 1.0, 0.002, 0.3, 0.1, 1.45, 1.0),
    Persona("Occasional user", 0.25, (0.35, 0.35, 0.15, 0.15), 2.6, -0.3, 0.000, 0.0, 0.2, 1.00, 0.65),
    Persona("Fast-growing digital", 0.15, (0.80, 0.12, 0.05, 0.03), 4.9, -0.1, 0.075, 1.0, 0.5, 1.00, 1.0),
]

_PREFIX = ["Indus", "Ravi", "Margalla", "Karakoram", "Sapphire", "Crescent", "Lotus", "Falcon",
           "Meridian", "Orient", "Summit", "Nova", "Zenith", "Harbor", "Cedar", "Saffron",
           "Monsoon", "Pinnacle", "Silverline", "Delta"]
_SECTOR = ["Textiles", "Foods", "Logistics", "Pharma", "Energy", "Motors", "Traders",
           "Chemicals", "Builders", "Retail", "Telecom", "Steel", "Agro", "Packaging"]
_SUFFIX = ["Ltd", "(Pvt) Ltd", "Industries", "Group", "Enterprises", "Corporation"]

BRANCHES = [
    ("0001", "Main Branch Karachi", "South", "Sindh", 0.0, 0.15),
    ("0002", "Clifton Karachi", "South", "Sindh", 0.0, 0.15),
    ("0003", "SITE Karachi", "South", "Sindh", 0.0, 0.15),
    ("0101", "Gulberg Lahore", "Central", "Punjab", 0.0, 0.16),
    ("0102", "Mall Road Lahore", "Central", "Punjab", 0.0, 0.16),
    ("0103", "Faisalabad Main", "Central", "Punjab", 0.0, 0.16),
    ("0104", "Multan Cantt", "Central", "Punjab", 0.0, 0.16),
    ("0201", "Blue Area Islamabad", "North", "Islamabad", 0.0, 0.16),
    ("0202", "Saddar Rawalpindi", "North", "Punjab", 0.0, 0.16),
    ("0301", "Peshawar University Road", "North", "Khyber Pakhtunkhwa", 0.0, 0.15),
    ("0401", "Quetta Jinnah Road", "West", "Balochistan", 0.0, 0.15),
]


def _company_names(n: int, rng: np.random.Generator) -> list[str]:
    names, seen = [], set()
    while len(names) < n:
        nm = f"{rng.choice(_PREFIX)} {rng.choice(_SECTOR)} {rng.choice(_SUFFIX)}"
        if nm not in seen:
            seen.add(nm)
            names.append(nm)
    return names


def _make_companies(n: int, rng: np.random.Generator) -> pd.DataFrame:
    weights = np.array([p.weight for p in PERSONAS])
    persona_idx = rng.choice(len(PERSONAS), size=n, p=weights / weights.sum())
    rows = []
    names = _company_names(n, rng)
    for i in range(n):
        p = PERSONAS[persona_idx[i]]
        mix = rng.dirichlet(np.array(p.mix) * 40)
        rows.append({
            "company_code": f"C{1001 + i}",
            "company_name": names[i],
            "persona": p.name,
            "persona_idx": int(persona_idx[i]),
            "branch_code": BRANCHES[rng.integers(len(BRANCHES))][0],
            "debit_account": "0" + "".join(rng.choice(list("0123456789"), 13)),
            "log_monthly_txn": p.log_monthly_txn + rng.normal(0, 0.45),
            "amount_shift": p.amount_shift + rng.normal(0, 0.3),
            "trend": p.trend + rng.normal(0, 0.006),
            **{f"mix_{k}": mix[k] for k in range(4)},
        })
    return pd.DataFrame(rows)


def _eid_windows(days: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    eids = pd.to_datetime(config.EID_DATES)
    pre = np.zeros(len(days), bool)
    holiday = np.zeros(len(days), bool)
    for e in eids:
        delta = (e - days).days
        pre |= (delta >= 1) & (delta <= 7)
        holiday |= (delta <= 0) & (delta >= -2)
    return pre, holiday


def generate(n_companies: int = 150, months: int = 24, end_month: str = "2026-09",
             anomaly_rate: float = 0.0006, seed: int = config.RANDOM_STATE):
    """Return (transactions, companies, company_details, branches)."""
    rng = np.random.default_rng(seed)
    companies = _make_companies(n_companies, rng)

    end = pd.Period(end_month, "M")
    periods = pd.period_range(end - months + 1, end, freq="M")
    frames = []

    for m_i, per in enumerate(periods):
        days = pd.date_range(per.start_time, per.end_time.normalize(), freq="D")
        dow = days.dayofweek.values
        dom = days.day.values
        last = days.days_in_month[0]
        pre_eid, eid_hol = _eid_windows(days)
        base_w = np.where(dow < 5, 1.0, np.where(dow == 5, 0.45, 0.15))
        base_w = np.where(eid_hol, base_w * 0.2, base_w)
        salary = (dom >= last - 4) | (dom <= 1)

        for c in companies.itertuples(index=False):
            p = PERSONAS[c.persona_idx]
            if rng.random() > p.p_active_month:
                continue
            level = np.exp(c.log_monthly_txn + c.trend * m_i)
            if per.month == 6:
                level *= p.june_boost
            level *= rng.lognormal(0, 0.10)
            w = base_w * (1 + p.month_end_boost * salary) * (1 + p.eid_boost * pre_eid)
            counts = rng.poisson(level * w / w.sum())
            n = counts.sum()
            if n == 0:
                continue
            day_idx = np.repeat(np.arange(len(days)), counts)
            mix = np.array([c.mix_0, c.mix_1, c.mix_2, c.mix_3])
            prod = rng.choice(4, size=n, p=mix)
            log_amt = PRODUCT_LOG_AMOUNT[prod] + c.amount_shift + rng.normal(0, 0.55, n)
            frames.append(pd.DataFrame({
                "company_code": c.company_code,
                "product_idx": prod,
                "transaction_date": days[day_idx],
                "amount": np.exp(log_amt),
                "publish_date": per.end_time.normalize(),
            }))

    tx = pd.concat(frames, ignore_index=True)
    tx["is_anomaly"] = False
    tx["anomaly_type"] = ""
    tx = _inject_anomalies(tx, companies, rng, anomaly_rate)

    # Presentation columns, in upload format
    tx["payment_mode"] = np.array(config.PRODUCTS)[tx["product_idx"]]
    tx["product_code"] = tx["payment_mode"].map(lambda m: PRODUCT_INFO[m][0])
    tx["product_name"] = tx["payment_mode"].map(lambda m: PRODUCT_INFO[m][1])
    tx["amount"] = np.where(tx["payment_mode"] == "COC",
                            np.round(tx["amount"], -2), np.round(tx["amount"], 2))
    tx["amount"] = tx["amount"].clip(lower=100)
    tx = tx.merge(companies[["company_code", "company_name", "debit_account"]], on="company_code")
    tx["status"] = np.where(rng.random(len(tx)) < 0.03, "Reject By Publisher", "Published by Customer")
    tx = tx.sort_values(["transaction_date", "company_code"]).reset_index(drop=True)
    tx["referemce_number"] = ("FT" + tx["transaction_date"].dt.strftime("%y%m%d")
                              + pd.Series(np.arange(len(tx)), dtype=str).str.zfill(9))
    tx = tx[config.UPLOAD_COLUMNS + ["is_anomaly", "anomaly_type"]]

    details = _company_details(companies, rng)
    branches = pd.DataFrame(BRANCHES, columns=["branchcode", "branchname", "region", "province",
                                               "commission_rate", "fed_rates"])
    return tx, companies, details, branches


def _inject_anomalies(tx: pd.DataFrame, companies: pd.DataFrame, rng, rate: float) -> pd.DataFrame:
    n = len(tx)
    n_events = max(int(n * rate), 30)

    # 1) amount spikes: an ordinary-looking transaction with a 20-80x amount
    spike_idx = rng.choice(n, size=n_events // 2, replace=False)
    tx.loc[spike_idx, "amount"] *= rng.uniform(20, 80, len(spike_idx))
    tx.loc[spike_idx, ["is_anomaly", "anomaly_type"]] = [True, "amount_spike"]

    extra = []
    # 2) bursts: dozens of near-identical transactions from one company on one day
    for _ in range(max(n_events // 40, 5)):
        r = tx.iloc[rng.integers(n)]
        k = int(rng.integers(40, 120))
        extra.append(pd.DataFrame({
            "company_code": r.company_code, "product_idx": int(r.product_idx),
            "transaction_date": r.transaction_date,
            "amount": r.amount * rng.uniform(0.97, 1.03, k),
            "publish_date": r.publish_date, "is_anomaly": True, "anomaly_type": "burst",
        }))
    # 3) a product the company almost never uses, at a large ticket size
    mix = companies[[f"mix_{k}" for k in range(4)]].to_numpy()
    for _ in range(max(n_events // 6, 5)):
        r = tx.iloc[rng.integers(n)]
        ci = companies.index[companies.company_code == r.company_code][0]
        rare = int(np.argmin(mix[ci]))
        extra.append(pd.DataFrame({
            "company_code": [r.company_code], "product_idx": [rare],
            "transaction_date": [r.transaction_date],
            "amount": [np.exp(PRODUCT_LOG_AMOUNT[rare] + 2.5 + rng.normal(0, 0.3))],
            "publish_date": [r.publish_date], "is_anomaly": [True], "anomaly_type": ["unusual_product"],
        }))
    return pd.concat([tx] + extra, ignore_index=True)


def _company_details(companies: pd.DataFrame, rng) -> pd.DataFrame:
    """One row per (company, product) in the shape of paymentcompanydetails,
    covering the three rate types the charge SQL understands."""
    rows = []
    for c in companies.itertuples(index=False):
        for prod in config.PRODUCTS:
            base = dict(
                co_code=c.company_code, company_name=c.company_name,
                address_line_1=f"Plot {rng.integers(1, 400)}, Industrial Area",
                address_line_2="Pakistan", branch_code=c.branch_code,
                debit_ac_no=c.debit_account,
                # same rules as add_company_view: IBFT credits PL55597, others PL52032;
                # PKR account = "PKR17237" + 4-digit branch code
                credit_ac_no="PL55597" if prod == "IBFT" else "PL52032",
                pkr_ac_no=f"PKR17237{c.branch_code.zfill(4)}",
                products=prod,
                charges_per_transaction=None, charges_percentage=None,
                condition_1_operator=None, condition_1_amount=None, condition_1_charge=None,
                condition_2_operator=None, condition_2_amount=None, condition_2_charge=None,
            )
            if prod == "IBFT":       # min(flat fee, % of amount)
                base.update(fixed_or_not_fixed="fixed", rate_type="per_transaction_or_percentage",
                            charges_per_transaction=float(rng.choice([15, 20, 25])),
                            charges_percentage=float(rng.choice([0.05, 0.1])))
            elif prod == "COC":      # throughput slabs
                base.update(fixed_or_not_fixed="fixed", rate_type="throughput_conditions",
                            condition_1_operator="<=", condition_1_amount=50000.0,
                            condition_1_charge=float(rng.choice([40, 50])),
                            condition_2_operator=">", condition_2_amount=50000.0,
                            condition_2_charge=float(rng.choice([90, 100, 120])))
            elif prod == "BCHQ":     # flat negotiated fee
                base.update(fixed_or_not_fixed="not_fixed", rate_type="dynamic",
                            charges_per_transaction=float(rng.choice([100, 150, 200])))
            else:
                base.update(fixed_or_not_fixed="fixed", rate_type="per_transaction_or_percentage",
                            charges_per_transaction=float(rng.choice([60, 75])),
                            charges_percentage=float(rng.choice([0.1, 0.15])))
            rows.append(base)
    return pd.DataFrame(rows)


def save(tx, companies, details, branches, out_dir=None, excel_months: int = 1) -> dict:
    out = out_dir or config.SYNTHETIC_DIR
    out.mkdir(parents=True, exist_ok=True)
    tx.to_parquet(out / "transactions.parquet", index=False)
    companies.to_csv(out / "companies_ground_truth.csv", index=False)
    details.to_csv(out / "paymentcompanydetails.csv", index=False)
    branches.to_csv(out / "branchdetails.csv", index=False)
    written = []
    for per in sorted(tx["publish_date"].dt.to_period("M").unique())[-excel_months:] if excel_months else []:
        month = tx[tx["publish_date"].dt.to_period("M") == per][config.UPLOAD_COLUMNS]
        path = out / f"upload_{per}.xlsx"
        month.to_excel(path, index=False)
        written.append(path)
    return {"rows": len(tx), "dir": str(out), "excel": [str(p) for p in written]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Generate synthetic SmartBill data")
    ap.add_argument("--companies", type=int, default=150)
    ap.add_argument("--months", type=int, default=24)
    ap.add_argument("--end-month", default="2026-09")
    ap.add_argument("--seed", type=int, default=config.RANDOM_STATE)
    ap.add_argument("--excel-months", type=int, default=1,
                    help="how many of the latest months to also write as upload-ready .xlsx")
    a = ap.parse_args(argv)
    config.ensure_dirs()
    tx, comp, det, br = generate(a.companies, a.months, a.end_month, seed=a.seed)
    info = save(tx, comp, det, br, excel_months=a.excel_months)
    print(f"Generated {info['rows']:,} transactions for {a.companies} companies "
          f"over {a.months} months -> {info['dir']}")
    for p in info["excel"]:
        print(f"  upload-ready file: {p}")


if __name__ == "__main__":
    main()
