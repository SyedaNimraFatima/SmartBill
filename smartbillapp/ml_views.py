"""Views for the Predictive Analytics page.

They only read the JSON files written by `python manage.py ml_train`, so the page
runs no database queries and stays fast however much data there is.
"""
import csv
import json
import threading
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render

from .views import custom_login_required


def _artifact_dir() -> Path:
    return Path(settings.ML_STORE) / "artifacts"


def load_artifact(name):
    """One of the ML pipeline's JSON outputs, or None if it is missing or unreadable."""
    path = _artifact_dir() / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@custom_login_required
def predictive_analytics(request):
    meta = load_artifact("meta")
    context = {"has_data": meta is not None, "meta": meta}
    if meta:
        context.update({
            "forecast": load_artifact("forecast"),
            "segments": load_artifact("segments"),
            "anomalies": load_artifact("anomalies"),
        })
    return render(request, "ml_insights.html", context)


@custom_login_required
def anomalies_csv(request):
    data = load_artifact("anomalies") or {"top": [], "month": "none"}
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="anomaly_alerts_{data["month"]}.csv"'
    cols = ["company_code", "company_name", "payment_mode", "transaction_date", "referemce_number",
            "amount", "typical_amount", "n_transactions", "alert_amount", "score", "reason"]
    writer = csv.writer(response)
    writer.writerow(cols)
    for row in data["top"]:
        writer.writerow([row.get(c, "") for c in cols])
    return response


def snapshot_upload_for_ml(df):
    """Called by ``upload_file_view`` after a successful load.

    Copies the cleaned month into the ML history store on a background thread,
    so the upload response is not delayed and an ML failure can never affect
    billing. ``paymentTransactions`` is truncated on every upload, so this is
    what lets forecasting accumulate history month after month.
    """
    def _save(frame):
        try:
            from ml import history
            history.save_month(frame)
        except Exception as exc:  # never let ML break the billing upload
            print(f"[ml] history snapshot skipped: {exc}")

    threading.Thread(target=_save, args=(df.copy(),), daemon=True).start()
