"""python manage.py ml_import_history old_uploads/*.xlsx

Backfills the ML history store from previous monthly upload files (same
format as the Upload File button). Applies the same cleaning as the upload
view. Does not touch the database.
"""
import pandas as pd
from django.core.management.base import BaseCommand

from ml import history


class Command(BaseCommand):
    help = "Import past monthly upload files (.xlsx/.csv/.parquet) into the ML history store."

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+")

    def handle(self, *args, **o):
        for f in o["files"]:
            if f.endswith(".csv"):
                df = pd.read_csv(f)
            elif f.endswith(".parquet"):
                df = pd.read_parquet(f)
            else:
                df = pd.read_excel(f)
            path = history.save_month(df)
            self.stdout.write(self.style.SUCCESS(f"{f}: {len(df):,} rows -> {path}"))
