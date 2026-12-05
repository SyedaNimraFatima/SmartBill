"""python manage.py ml_train [--source auto|synthetic|history]"""
from django.core.management.base import BaseCommand

from ml import pipeline


class Command(BaseCommand):
    help = "Train forecasting, segmentation and anomaly models and refresh the Predictive Analytics page."

    def add_arguments(self, parser):
        parser.add_argument("--source", choices=["auto", "synthetic", "history"], default="auto",
                            help="auto = uploaded history once >= 13 months exist, otherwise synthetic data")

    def handle(self, *args, **o):
        pipeline.run(o["source"])
