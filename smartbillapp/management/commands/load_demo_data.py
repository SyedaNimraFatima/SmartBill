"""python manage.py load_demo_data

DEMO / DOCKER ONLY. Loads the synthetic branch and company configuration, a
demo login, and the latest synthetic month into an EMPTY database so the app
can be explored without confidential data. Refuses to run if
paymentcompanydetails already contains rows (i.e. a real database).
"""
import io
from pathlib import Path

import pandas as pd
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from ml import config


def _copy(cur, table, df):
    """Bulk-load a DataFrame with COPY. Works with psycopg2 and psycopg 3
    (Django uses psycopg 3 when it is installed)."""
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    sql = f"COPY {table} ({', '.join(df.columns)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')"
    if hasattr(cur, "copy_expert"):          # psycopg2
        buf.seek(0)
        cur.copy_expert(sql, buf)
    else:                                    # psycopg 3
        with cur.copy(sql) as cp:
            cp.write(buf.getvalue())


class Command(BaseCommand):
    help = "Load synthetic demo data into an empty SmartBill database (demo/Docker only)."

    def add_arguments(self, parser):
        parser.add_argument("--create-tables", action="store_true",
                            help="run docker/init.sql first (tables are created only if missing)")
        parser.add_argument("--skip-if-loaded", action="store_true",
                            help="exit quietly (instead of failing) when config data already exists")
        parser.add_argument("--user", default="demo.user")
        parser.add_argument("--password", default="demo123")

    def handle(self, *args, **o):
        syn = config.SYNTHETIC_DIR
        if not (syn / "transactions.parquet").exists():
            raise CommandError("No synthetic data - run `python manage.py generate_synthetic_data` first.")
        with connection.cursor() as c:
            if o["create_tables"]:
                c.execute((Path(settings.BASE_DIR) / "docker" / "init.sql").read_text())
            c.execute("SELECT COUNT(*) FROM paymentcompanydetails")
            if c.fetchone()[0] > 0:
                if o["skip_if_loaded"]:
                    self.stdout.write("Company configuration already present - demo data not loaded.")
                    return
                raise CommandError("paymentcompanydetails is not empty - refusing to load demo data "
                                   "into what looks like a real database.")
            raw = c.cursor  # the driver's own cursor, which has the COPY methods
            _copy(raw, "branchdetails", pd.read_csv(syn / "branchdetails.csv", dtype={"branchcode": str}))
            det = pd.read_csv(syn / "paymentcompanydetails.csv", dtype={"branch_code": str})
            _copy(raw, "paymentcompanydetails", det)
            tx = pd.read_parquet(syn / "transactions.parquet")
            latest = tx["publish_date"].max()
            month = tx[tx["publish_date"] == latest][config.UPLOAD_COLUMNS]
            c.execute("TRUNCATE TABLE paymentTransactions RESTART IDENTITY")
            _copy(raw, "paymentTransactions", month)
            c.execute("INSERT INTO users (username, password) VALUES (%s, %s) ON CONFLICT (username) DO NOTHING",
                      [o["user"], make_password(o["password"])])
        self.stdout.write(self.style.SUCCESS(
            f"Loaded {len(det)} company/product configs and {len(month):,} transactions for "
            f"{latest:%B %Y}. Log in as {o['user']} / {o['password']}."))
