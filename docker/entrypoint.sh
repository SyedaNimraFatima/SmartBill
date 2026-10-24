#!/bin/sh
# Prepares a self-contained demo on first start; later starts skip the slow steps.
set -e
STORE="${SMARTBILL_ML_STORE:-ml_store}"

python manage.py migrate --noinput            # Django's own tables (sessions etc.)

if [ ! -f "$STORE/synthetic/transactions.parquet" ]; then
  echo ">> Generating synthetic data (~30s)"
  python manage.py generate_synthetic_data
fi

# Only loads into an empty database; refuses if real config data is present.
python manage.py load_demo_data --skip-if-loaded

if [ ! -f "$STORE/artifacts/meta.json" ]; then
  echo ">> Training ML models (~2-3 min)"
  python manage.py ml_train
fi

echo ">> SmartBill running on http://localhost:8000  (login: demo.user / demo123)"
exec python manage.py runserver 0.0.0.0:8000
