"""python manage.py generate_synthetic_data [--companies 150 --months 24]"""
from django.core.management.base import BaseCommand

from ml import synthetic


class Command(BaseCommand):
    help = "Generate fictional SmartBill transactions + config tables for demos and ML."

    def add_arguments(self, parser):
        parser.add_argument("--companies", type=int, default=150)
        parser.add_argument("--months", type=int, default=24)
        parser.add_argument("--end-month", default="2026-09")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--excel-months", type=int, default=1)

    def handle(self, *args, **o):
        synthetic.main(["--companies", str(o["companies"]), "--months", str(o["months"]),
                        "--end-month", o["end_month"], "--seed", str(o["seed"]),
                        "--excel-months", str(o["excel_months"])])
