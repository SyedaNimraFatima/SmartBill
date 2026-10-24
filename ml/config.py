"""Shared constants and paths for the SmartBill ML layer.

The ML layer is deliberately independent of Django and of the PostgreSQL
schema: it reads transactions in the same column layout as the monthly upload
file and writes its outputs (model artefacts, metrics, charts) to ``ml_store/``.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SMARTBILL_ML_STORE", ROOT / "ml_store"))

SYNTHETIC_DIR = STORE / "synthetic"          # generated demo data
HISTORY_DIR = STORE / "history"              # one parquet per uploaded month
ARTIFACT_DIR = STORE / "artifacts"           # JSON read by the dashboard
REPORT_DIR = STORE / "reports"               # markdown + PNG for the README

# Products after the upload view's normalisation (views.upload_file_view)
PRODUCTS = ["IBFT", "COC", "BCHQ", "CHEQUE OUTSOURCING"]

# Exactly the columns the upload view requires, in its order.
UPLOAD_COLUMNS = [
    "company_code", "company_name", "payment_mode", "product_code",
    "product_name", "amount", "status", "transaction_date",
    "debit_account", "referemce_number", "publish_date",
]

# Same mapping the upload view applies, so history files are comparable.
PAYMENT_MODE_MAP = {
    "PO": "BCHQ",
    "CASH": "COC",
    "CHEQU": "CHEQUE OUTSOURCING",
    "CHEQUE": "CHEQUE OUTSOURCING",
}
EXCLUDED_MODES = {"RTGS", "IFT"}

# Approximate Eid dates in Pakistan (moon-sighting can move these by a day).
# Used both by the synthetic generator and as forecasting features.
EID_DATES = [
    "2023-04-22", "2023-06-29",
    "2024-04-10", "2024-06-17",
    "2025-03-31", "2025-06-07",
    "2026-03-20", "2026-05-27",
    "2027-03-10", "2027-05-17",
]

RANDOM_STATE = 42


def ensure_dirs() -> None:
    for d in (SYNTHETIC_DIR, HISTORY_DIR, ARTIFACT_DIR, REPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)
