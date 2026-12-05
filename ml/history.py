"""Monthly history store for the ML layer.

The upload view TRUNCATEs ``paymentTransactions`` before loading each month, so
PostgreSQL only ever holds the current month. Forecasting and per-customer
behaviour need many months, so the ML layer keeps its own append-only copy:
one compressed Parquet file per publish month under ``ml_store/history/``.

Files get there in three ways (none of which touch the database schema):

* automatically, after every successful upload (hook in ``upload_file_view``);
* ``python manage.py ml_snapshot``  - copies the month currently in Postgres;
* ``python manage.py ml_import_history <files.xlsx>`` - backfills old monthly
  upload files.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import config


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the same cleaning as the upload view so history matches Postgres."""
    df = df.dropna(how="all").drop_duplicates().copy()
    df.columns = df.columns.str.strip().str.lower().str.replace(" ", "_")
    missing = [c for c in config.UPLOAD_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")
    df = df[config.UPLOAD_COLUMNS]
    df = df[~df["payment_mode"].isin(config.EXCLUDED_MODES)]
    df["payment_mode"] = df["payment_mode"].replace(config.PAYMENT_MODE_MAP)
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["transaction_date"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df["publish_date"] = pd.to_datetime(df["publish_date"], errors="coerce")
    for c in ("company_code", "company_name", "payment_mode", "product_code", "product_name",
              "status", "debit_account", "referemce_number"):
        df[c] = df[c].astype(str)
    return df.reset_index(drop=True)


def save_month(df: pd.DataFrame, history_dir: Path | None = None) -> Path:
    """Write one month to history; re-uploading a month replaces its file."""
    history_dir = history_dir or config.HISTORY_DIR
    history_dir.mkdir(parents=True, exist_ok=True)
    df = normalise(df)
    month = df["publish_date"].max()
    if pd.isna(month):
        month = df["transaction_date"].max()
    path = history_dir / f"{month:%Y-%m}.parquet"
    df.to_parquet(path, index=False)
    return path


def load_history(history_dir: Path | None = None) -> pd.DataFrame:
    history_dir = history_dir or config.HISTORY_DIR
    files = sorted(history_dir.glob("*.parquet"))
    if not files:
        return pd.DataFrame(columns=config.UPLOAD_COLUMNS)
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


def load_source(source: str = "auto", min_months: int = 13) -> tuple[pd.DataFrame, str]:
    """Return (transactions, source_used).

    ``auto`` uses real history once at least ``min_months`` months have been
    collected and falls back to the synthetic demo data before that.
    """
    if source in ("auto", "history"):
        hist = load_history()
        n_months = hist["publish_date"].dt.to_period("M").nunique() if len(hist) else 0
        if source == "history" or n_months >= min_months:
            if not len(hist):
                raise FileNotFoundError("No history snapshots found in " + str(config.HISTORY_DIR))
            return hist, "history"
    path = config.SYNTHETIC_DIR / "transactions.parquet"
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found - run `python -m ml.synthetic` (or `manage.py generate_synthetic_data`)")
    return pd.read_parquet(path), "synthetic"
