# SmartBill: Cash Management Billing with Predictive Analytics

SmartBill is a Django and PostgreSQL application that automates transaction-charge billing for a bank's cash management clients, and then adds a machine learning layer on top: volume forecasting, customer segmentation, anomaly detection and LLM-drafted invoice emails. Work that used to take roughly three weeks of manual Excel calculation across 8M+ monthly records now takes 3–5 minutes from file upload to finished invoices.

---

## Contents

- [Overview](#overview)
- [My Role](#my-role)
- [Screenshots](#screenshots)
- [Machine Learning Layer](#machine-learning-layer)
- [Why These Choices](#why-these-choices)
- [Engineering Checks](#engineering-checks)
- [Technology Stack](#technology-stack)
- [Installation](#installation)
- [Running the ML Pipeline](#running-the-ml-pipeline)
- [Emailing Invoices](#emailing-invoices)
- [Limitations and Future Work](#limitations-and-future-work)
- [Licence](#licence)
- [Contact](#contact)

---

## Overview

Each month, the bank charges its corporate clients for the transactions they run through different channels:

- Banker Cheque (BCHQ)
- Cash on Counter (COC)
- Inter Bank Fund Transfer (IBFT)
- Cheque Outsourcing
- Other configurable products

Every client has its own rates, slabs and tax (FED) treatment. SmartBill applies all of these to the month's transactions with one set-based PostgreSQL query built from Common Table Expressions (CTEs) and JOINs. It then produces the billing table, payment vouchers, PDF invoices and analytics dashboards.

| Before | After |
|---|---|
| Many interlinked Excel sheets | One centralised database and application |
| Error-prone manual formulas | Rules applied the same way to every row, with tests |
| Spreadsheets crashing on large files | 8M+ records handled inside PostgreSQL |
| Purely retrospective reporting | Forecasts, segments and anomaly alerts for the coming month |

**Why the demo uses synthetic data.** Banking data is confidential, and publishing even a sample would be a data breach. Everything shown in this repository runs on a synthetic dataset that I generated to mirror the real upload format and the patterns I observed in practice (`ml/synthetic.py`). No real client, account or transaction data is included. Nothing in the application depends on the synthetic set; see [Using real data](#using-real-data).

---

## My Role

I built the billing pipeline at a bank, where it replaced the manual monthly process. The ML layer, tests, benchmark and Docker packaging were added independently, on synthetic data.

---

## Screenshots

### Billing workflow

| Monthly billing table | Payment voucher |
|---|---|
| ![Home page](screenshots/home%20page.png) | ![Voucher page](screenshots/voucher%20page.png) |

| PDF invoice generation | Invoice preview |
|---|---|
| ![PDF generation](screenshots/pdf%20generation%20page.png) | ![Invoice preview](screenshots/invoice%20preview.png) |

### Descriptive analytics

![Monthly insights](screenshots/monthly%20insights.png)

### Predictive analytics

| Next-month forecast | Customer segments |
|---|---|
| ![Monthly forecast](screenshots/monthly%20forecast.png) | ![Customer segments](screenshots/customer%20segment.png) |

![Anomaly alerts](screenshots/anomaly%20alerts.png)

### AI-drafted invoice email

| LLM drafting the email | Draft with number check | Email as received |
|---|---|---|
| ![LLM writing email](screenshots/llm%20writing%20email.png) | ![AI email preview](screenshots/ai%20generated%20email%20preview.png) | ![Email received](screenshots/email%20received.png) |

<details>
<summary><b>More screenshots: company and branch management</b></summary>

| Add new company | Add new branch |
|---|---|
| ![Add company](screenshots/add%20new%20company.png) | ![Add branch](screenshots/add%20new%20branch.png) |

| Bulk import companies | Search existing companies |
|---|---|
| ![Bulk import](screenshots/bulk%20import%20new%20companies.png) | ![Search companies](screenshots/search%20existing%20companies.png) |

| Sending email | Email sent to customer |
|---|---|
| ![Email sending](screenshots/email%20sending.png) | ![Email sent](screenshots/email%20invoice%20send%20to%20customer.png) |

</details>

---

## Machine Learning Layer

The ML pipeline (`ml/`) reads each month's transactions and powers the Predictive Analytics page. It only reads data: the billing SQL and the existing pages are unchanged.

| Component | Method | Result on synthetic data* |
|---|---|---|
| **Volume forecasting** | Four models compared per product in a six-month rolling backtest: a seasonal-naive baseline, Holt-Winters on daily values, exponential smoothing on monthly totals, and a two-level model (monthly total plus a gradient-boosted daily calendar shape). The best model is chosen per product. | Monthly error of **1.4–3.4% MAPE** for the chosen models, against 3.5–7.8% for the baseline (see [Why These Choices](#why-these-choices)) |
| **Customer segmentation** | 10 behavioural features per company, standardised, then K-Means. The number of clusters is chosen by silhouette score, segments are named automatically from their centroids, and PCA gives a 2-D map. | 4 segments; **ARI 0.88** against the generator's 5 hidden customer types |
| **Anomaly detection** | Isolation Forest on company-relative features, trained on the previous month. It flags the top 0.5% of transactions, and alerts are grouped per company, day and product with a plain-English reason. | **Average precision 0.56, recall 90%**, against 0.23 and 23% for a z-score rule (\|z\| > 3.5) |
| **AI invoice email** | A local LLM (Ollama, `llama3.2`) drafts each email from the invoice figures, the customer's segment and its anomaly alerts. Numbers are checked against the facts, and a person reviews the draft. | Unsupported numbers are flagged in the dialog |

\*Full write-up with tables and charts: [`docs/model_report.md`](docs/model_report.md).

### Data flow

```
Monthly .xlsx upload ──► upload_file_view ──► PostgreSQL (current month; CTE/JOIN billing queries)
                               │
                               └─► ml_store/history/YYYY-MM.parquet   (snapshot after each upload)
                                              │
                    python manage.py ml_train ▼
              forecasting · segmentation · anomaly detection ──► ml_store/artifacts/*.json ──► /predictive/
```

The upload view replaces `paymentTransactions` each month, so the ML layer keeps its own month-by-month history.

---

## Why These Choices

### How I judged the forecasts: backtesting and MAPE

I used a rolling-origin backtest. For each of the last six months, I trained only on data before that month (at least 12 months of it) and forecast the whole month, which is how the system is used. MAPE (mean absolute percentage error) measures how far, on average, the forecast monthly total misses the actual one.

Every model is compared with a seasonal-naive baseline that repeats each weekday's average over the last four weeks. The best model for each product is chosen on the same six months that its error is reported on, so the reported error is slightly optimistic.

### Why Holt-Winters fails on daily data

Holt-Winters (exponential smoothing) was included as the standard classical method for series with trend and seasonality. It forecasts by weighting recent observations most heavily and projecting the current level and weekly pattern forward. In this data, most companies run payroll at the end of the month, so volume spikes sharply in the last few days. Every training window ends on that spike, so the model treats the peak as the new normal and forecasts an entire month at peak volume. Its monthly error of 30–149% is far worse than the baseline.

The two-level model separates how much happens in a month from when it happens within the month. It forecasts the monthly total from the trend and the same month last year, then spreads it across days with a gradient-boosted calendar model that has learned the weekday, salary-window and Eid effects.

The same idea works for exponential smoothing. Fitted on monthly totals with a damped trend, the spike sits inside each total instead of at the end of the series, and its error falls to 1.6–3.5%. It has no yearly seasonal term, because that would need two full years of training months.

### What ARI means, and why I could measure it

K-Means groups companies with similar behaviour, but clustering has no "correct answer" in real data, which makes it hard to evaluate. Because I generated the synthetic data, I knew each company's hidden customer type (for example payroll disburser or cash-heavy retailer), so I could test whether the clusters rediscovered them.

The Adjusted Rand Index (ARI) answers that question. It looks at every pair of companies and asks whether the clustering and the true types agree on whether the two belong together, then adjusts for the agreement that random grouping would produce by chance. An ARI of 0 means no better than chance and 1 means perfect agreement, so 0.88 means the segments closely match the true customer types. The main disagreement: the model merged "payroll disbursers" with "fast-growing digital users", which is plausible because both rely heavily on IBFT at month-end.

### Why Isolation Forest instead of a z-score rule

A z-score rule flags a transaction when its amount lies far from the average. It is simple and transparent, but it only looks at amount. It catches every unusually large payment, yet it cannot see a burst of many ordinary-sized, near-duplicate transactions, which is a common sign of error or misuse. It found none of the bursts.

Isolation Forest builds many random trees that split the data, and unusual points need fewer splits to be separated from everything else. It is given several company-relative features at once: amount against the company's own history, how rarely the company uses that product, excess daily volume and near-duplicate amounts. It can therefore recognise anomalies that are unremarkable on any single feature but strange in combination, and it catches 90% of bursts (89.7% of all anomalies).

The cost is slightly lower recall on amount spikes (85% against 100%) and lower precision (32% against 41%), because some extreme but legitimate transactions are also flagged. These are cases an analyst would review anyway. The two methods use different thresholds, so average precision, which does not depend on a threshold, is the fairest single comparison.

### Guarding against invented figures

Language models can produce fluent text containing wrong figures, which is unacceptable in an invoice. The model receives only a small set of aggregated facts taken from the same code that builds the PDF, and it runs locally, so no client data leaves the machine. Every number in its draft is checked automatically against those facts.

A small model also tends to follow a conditional instruction even when its condition is false. Given the rule "if unusual transactions are listed, ask the customer to confirm them", it asked a company with no alerts to confirm an invented amount and date. The guardrails are therefore layered:

1. The anomaly instruction is included only when alerts actually exist; otherwise the model is told explicitly not to mention any.
2. If the facts contain no alerts, any sentence about unusual or flagged transactions is removed deterministically, whatever the model writes.
3. If the draft still contains numbers absent from the facts, the model is asked once to correct itself, and the revision is kept only if it is more accurate.
4. Any number that remains unsupported is highlighted, and a person must review the draft before it is sent.

Each layer is covered by a test reproducing this failure (`tests/test_ai_email.py`).

---

## Engineering Checks

- **Benchmark** (`benchmarks/benchmark_charges.py`): the production billing query against pandas and row-by-row Python. Once the time to fetch the data is counted, the in-database query is the fastest (2.75 s for 2M rows, against 13 s for pandas and 19 s row by row), and it avoids holding millions of rows in the web server's memory. Details: [`benchmarks/results.md`](benchmarks/results.md).
- **Tests** (`pytest`): unit tests for every rate type and slab boundary, a parity test showing that the PostgreSQL query and an independent Python implementation agree to the paisa, and behavioural tests for each model.
- **Docker packaging**: see [Installation](#installation).

---

## Technology Stack

| Area | Tools |
|---|---|
| Backend | Python, Django, PostgreSQL (CTEs, JOINs, indexed tables) |
| Data processing | pandas, NumPy, OpenPyXL, PyArrow (Parquet history) |
| Machine learning | scikit-learn (K-Means, Isolation Forest, gradient boosting, PCA), statsmodels (exponential smoothing) |
| Generative AI | Ollama with `llama3.2`, run locally |
| Visualisation | Plotly, Matplotlib |
| Reporting | ReportLab (PDF invoices), SMTP email |
| Frontend | Bootstrap 5, Font Awesome, HTML/CSS/JavaScript |
| Quality and deployment | pytest, Docker, Docker Compose |

---

## Installation

### Quick start with Docker (synthetic demo data)

```bash
docker compose up --build
# Starts PostgreSQL, loads demo data and trains the models (about 3–4 minutes).
# Open http://localhost:8000 and log in as demo.user / demo123
```

### Manual setup

Prerequisites: Python 3.10+, PostgreSQL 12+.

```bash
git clone https://github.com/SyedaNimraFatima/SmartBill.git
cd SmartBill

python -m venv venv
source venv/bin/activate        # macOS/Linux
venv\Scripts\activate           # Windows

pip install -r requirements.txt
```

### Configure with a `.env` file

Settings are read from a file named `.env` next to `manage.py`. The file is git-ignored, so passwords never reach GitHub. Create it yourself with the values you need:

```ini
# Django
DJANGO_SECRET_KEY=any-long-random-string
DJANGO_DEBUG=true

# Database
POSTGRES_DB=smartbill_db
POSTGRES_USER=your_username
POSTGRES_PASSWORD=your_password
POSTGRES_HOST=localhost
POSTGRES_PORT=5432

# Email (optional)
DEFAULT_FROM_EMAIL=you@example.com
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=you@example.com
EMAIL_HOST_PASSWORD=your_gmail_app_password

# Local LLM (optional)
OLLAMA_MODEL=llama3.2
OLLAMA_URL=http://localhost:11434
```

Then set up the database and start the server:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/

### Email and AI drafting (optional)

- **Gmail:** create an [App Password](https://myaccount.google.com/apppasswords), put it in `EMAIL_HOST_PASSWORD`, and check the setup with `python manage.py send_test_email you@example.com`.
- **Local LLM:** install [Ollama](https://ollama.com) and run `ollama pull llama3.2` once. From Docker, set `OLLAMA_URL=http://host.docker.internal:11434`.

---

## Running the ML Pipeline

```bash
python manage.py generate_synthetic_data        # demo data (once)
python manage.py ml_train                       # train all models and refresh /predictive/
python manage.py ml_snapshot                    # copy the month currently in PostgreSQL into ML history
python manage.py ml_import_history old/*.xlsx   # backfill history from past monthly files (real data)
python benchmarks/benchmark_charges.py          # SQL vs pandas vs row-by-row benchmark
pytest                                          # tests (the SQL parity test needs PostgreSQL)
```

On an empty local database, `python manage.py load_demo_data --create-tables` loads the synthetic configuration and the latest month. It refuses to run if company configuration already exists.

### Using real data

Real data can be loaded in either of two ways:

1. **Excel upload.** Upload the monthly transactions file on the Home page, exactly as in production.
2. **Direct database load.** Insert the data straight into the PostgreSQL tables (`paymentTransactions`, `paymentcompanydetails`, `branchdetails`).

The models switch to real data once it has at least 13 months of history: each forecasting model is trained on at least 12 months before the month it is tested on. On real history, report aggregate metrics only.

---

## Emailing Invoices

PDF Generation → Send Email emails a company's invoice PDF (the same file as Download PDF). Without an email password, nothing is sent: each email is saved as a file in `sent_emails/`, so the feature can be demonstrated safely.

The email dialog has a Draft with AI button, which drafts the message with the local LLM and its number checks (see [Guarding against invented figures](#guarding-against-invented-figures)).

---

## Limitations and Future Work

**Limitations**

- Results on synthetic data validate the methods, not accuracy on real bank data.
- Eid dates are approximate (they depend on moon sighting) and must be extended each year in `ml/config.py`.
- Forecast intervals are derived from six backtest months, so they are coarse.
- There is no role-based access control yet; security currently relies on login, session timeouts and CSRF protection.

**Planned work**

- Retrain the models automatically after each upload
- Role-based access control
- A REST API for billing and forecast outputs
- Query caching and connection pooling for larger volumes

---

## Licence

© 2026 Nimra Fatima. All rights reserved.

This code is shared for viewing and evaluation only. It may not be copied, modified, distributed or used, in whole or in part, without my prior written permission. To request permission, email inimrasyed@gmail.com. Full terms are in [`LICENSE`](LICENSE).

---

## Contact

Nimra Fatima
inimrasyed@gmail.com
GitHub: [SyedaNimraFatima](https://github.com/SyedaNimraFatima)
