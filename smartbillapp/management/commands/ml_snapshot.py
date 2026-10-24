"""python manage.py ml_snapshot

Copies the month currently loaded in paymentTransactions into the ML history
store. Read-only on the database (a plain SELECT); useful once after
installing the ML layer, since later uploads are snapshotted automatically.
"""
import pandas as pd
from django.core.management.base import BaseCommand
from django.db import connection

from ml import config, history


class Command(BaseCommand):
    help = "Save the current paymentTransactions month to the ML history store (read-only)."

    def handle(self, *args, **o):
        cols = ", ".join(config.UPLOAD_COLUMNS)
        with connection.cursor() as cur:
            cur.execute(f"SELECT {cols} FROM public.paymentTransactions")
            df = pd.DataFrame(cur.fetchall(), columns=config.UPLOAD_COLUMNS)
        if df.empty:
            self.stdout.write(self.style.WARNING("paymentTransactions is empty - nothing to snapshot."))
            return
        path = history.save_month(df)
        self.stdout.write(self.style.SUCCESS(f"Saved {len(df):,} rows -> {path}"))
