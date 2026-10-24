# SmartBill: Cash Management Billing with Predictive Analytics

SmartBill is a Django and PostgreSQL application that automates transaction-charge billing for a bank's cash management clients, and then adds a machine learning layer on top: volume forecasting, customer segmentation, anomaly detection and LLM-drafted invoice emails. Work that used to take roughly three weeks of manual Excel calculation across 8M+ monthly records now takes 3–5 minutes from file upload to finished invoices.

---

## Contents

- [Overview](#overview)
- [My Role and How the Project Evolved](#my-role-and-how-the-project-evolved)
- [Screenshots](#screenshots)
- [Machine Learning Layer](#machine-learning-layer)
- [The Methods, Explained in My Own Words](#the-methods-explained-in-my-own-words)
- [Engineering Checks](#engineering-checks)
- [Technology Stack](#technology-stack)
- [Installation](#installation)
- [Running the ML Pipeline](#running-the-ml-pipeline)
- [Emailing Invoices and Drafting with AI](#emailing-invoices-and-drafting-with-ai)
- [Limitations and Future Work](#limitations-and-future-work)
- [License](#license)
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
| About 3 weeks of manual processing | 3–5 minutes from upload to invoices |
| Many interlinked Excel sheets | One centralised database and application |
| Error-prone manual formulas | Rules applied the same way to every row, with tests |
| Spreadsheets crashing on large files | 8M+ records handled inside PostgreSQL |
| Purely retrospective reporting | Forecasts, segments and anomaly alerts for the coming month |

---

## My Role and How the Project Evolved

I built SmartBill while working as a data scientist, where it replaced the manual monthly billing process. From the start it was more than a calculator: the original version already offered predictive views on the bank's live transaction data alongside the descriptive dashboards.

After leaving that role, I continued to develop the project on my own to deepen and broaden my skills. In this later phase I rebuilt the predictive side into a rigorous, testable pipeline. I compared each forecasting model against a naive baseline on held-out months, added customer segmentation and anomaly detection with measurable evaluation, introduced a locally run LLM for invoice emails with a safeguard against invented figures, and added automated tests, a performance benchmark and Docker packaging.

**Why the demo uses synthetic data.** Banking data is confidential, and publishing even a sample would be a data breach. Everything shown in this repository therefore runs on a synthetic dataset that I generated to mirror the real upload format and the patterns I observed in practice (`ml/synthetic.py`). No real client, account or transaction data is included.

**It still works with real data.** Nothing in the application depends on the synthetic set. Real data can be loaded in either of two ways:

1. **Excel upload.** Upload the monthly transactions file on the Home page, exactly as in production.
2. **Direct database load.** Insert the data straight into the PostgreSQL tables (`paymentTransactions`, `paymentcompanydetails`, `branchdetails`).

Past months can be backfilled into the ML history with `python manage.py ml_import_history`. Once six real months exist, the models train on real data instead of synthetic data.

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

The ML pipeline (`ml/`) reads each month's transactions and powers the **Predictive Analytics** page. It only reads data: the billing SQL and the existing pages are unchanged.

| Component | Method | Result on synthetic data* |
|---|---|---|
| **Volume forecasting** | For each product, four models compete in a six-month rolling backtest: a seasonal-naive baseline, Holt-Winters on daily values, Holt-Winters on monthly totals, and a two-level model (monthly trend plus a gradient-boosted daily calendar shape covering weekdays, the month-end salary window, pre-Eid and Eid holidays). The winner is chosen per product. | Monthly error of **1.4–3.5% MAPE**, against 3.5–7.8% for the naive baseline |
| **Customer segmentation** | 10 behavioural features per company, standardised, then K-Means. The number of clusters is chosen by silhouette score, segments are named automatically from their centroids, and PCA gives a 2-D map. | 4 segments; **ARI 0.88** against the generator's hidden customer types |
| **Anomaly detection** | Isolation Forest on company-relative features (amount against the company's own history, product rarity, excess daily volume, near-duplicate amounts). It is trained on prior months, and alerts are grouped per company, day and product with a plain-English reason. | **ROC-AUC 0.995, recall 90%**, against 23% recall for a z-score rule |
| **AI invoice email** | A local LLM (Ollama, `llama3.2`) drafts each email from the invoice figures, the customer's segment and its anomaly alerts. Every number in the draft is checked against the facts, and a person reviews it before sending. | Invented numbers are flagged in the dialog |

\*The full write-up with tables and charts is in [`docs/model_report.md`](docs/model_report.md). These figures show that each method recovers structure known to exist in the synthetic data. They are not claims about accuracy on real bank data.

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

## The Methods, Explained in My Own Words

### Why Holt-Winters fails on daily data, and how I fixed it

Holt-Winters is an exponential smoothing method: it forecasts by weighting recent observations most heavily and projecting the current level, trend and seasonal pattern forward. That strength becomes a weakness here. In this data, most companies run payroll at the end of the month, so volume spikes sharply in the last few days. Every training window ends on that spike, so the model treats the peak as the new normal and forecasts an entire month at peak volume. The resulting error of 30–149% is far worse than the naive baseline.

The diagnosis suggested the remedy: separate *how much* happens in a month from *when* it happens within the month. My two-level model forecasts the monthly total first and then distributes it across days with a gradient-boosted calendar model that has learned the weekday, salary-window and Eid effects. The same idea also rescues Holt-Winters. Fitted on monthly totals, where the spike is absorbed inside each total rather than sitting at the end of the series, its error falls to 1.6–3.5%. A model is only as sound as the fit between its assumptions and the structure of the data.

### How I judged the forecasts: backtesting and MAPE

Rather than trusting a single train/test split, I used a rolling-origin backtest. For each of the last six months, I trained only on data before that month and forecast the whole month, which mimics how the system is actually used. MAPE (mean absolute percentage error) measures how far, on average, the forecast monthly total misses the actual one. Every model is compared against a seasonal-naive baseline, because a sophisticated model that cannot beat a simple repeat of the past adds complexity without adding value.

### What ARI means, and why I could measure it

K-Means groups companies with similar behaviour, but clustering has no "correct answer" in real data, which makes it hard to evaluate. Because I generated the synthetic data, I knew each company's hidden customer type (for example payroll disburser or cash-heavy retailer), so I could test whether the clusters rediscovered them.

The Adjusted Rand Index (ARI) answers that question. It looks at every pair of companies and asks whether the clustering and the true types agree on whether the two belong together. It then adjusts for the agreement that random grouping would produce by chance. An ARI of 0 means no better than chance and 1 means perfect agreement, so **0.88** means the segments closely match the true customer types. The main disagreement is instructive: the model merged "payroll disbursers" with "fast-growing digital users", which is plausible because both rely heavily on IBFT at month-end.

To choose the number of clusters, I used the silhouette score, which rewards clusters that are tight internally and well separated from one another. PCA compresses the ten features into two dimensions so the segments can be seen on a map.

### Why Isolation Forest outperforms a z-score rule

A z-score rule flags a transaction when its amount lies far from the average. It is simple and transparent, but it has a single blind spot that undermines it: it only looks at amount. It catches every unusually large payment, yet it cannot see a burst of many ordinary-sized, near-duplicate transactions, which is a common sign of error or misuse. It therefore found 0% of the bursts and only 23% of anomalies overall.

Isolation Forest works on a different principle. It builds many random trees that split the data, and it relies on the fact that unusual points are easier to isolate: they need fewer splits to be separated from everything else. Because I gave it several company-relative features at once (amount against the company's own history, how rarely the company uses that product, excess daily volume, near-duplicate amounts), it can recognise anomalies that are unremarkable on any single feature but strange in combination. This raised overall recall to about 90% and ROC-AUC to 0.995. The trade-off is lower precision: some genuinely extreme but legitimate transactions are also flagged. In practice these are exactly the cases an analyst should review, so the model's job is to prioritise a person's attention, not to replace their judgement.

### Keeping the LLM honest

Language models can produce fluent text containing figures that are simply wrong, which is unacceptable in an invoice. I constrained the model in several ways. It receives only a small set of aggregated facts taken from the same code that builds the PDF, and it runs locally, so no client data leaves the machine. Every number in its draft is then checked automatically against those facts.

Testing exposed a subtler failure. For a company with no anomaly alerts, the model still asked the customer to "confirm unusual transactions" and supplied a plausible but entirely fictitious amount and date. The number check caught the invented figure, but the episode revealed the cause: my prompt always contained the conditional rule "if unusual transactions are listed, ask the customer to confirm them", and a small model tends to act on such a rule even when its condition is false. I therefore made the guardrails layered rather than relying on one safeguard:

1. The anomaly instruction is included only when alerts actually exist; otherwise the model is told explicitly not to mention any.
2. If the facts contain no alerts, any sentence about unusual or flagged transactions is removed deterministically, whatever the model writes.
3. If the draft still contains numbers absent from the facts, the model is asked once to correct itself, and the revision is kept only if it is more accurate.
4. Any number that remains unsupported is highlighted, and a person must review the draft before it is sent.

Each layer is covered by a test reproducing the original failure (`tests/test_ai_email.py`). The broader lesson is that a model's output should be verified against the source of truth, not trusted because it reads convincingly.

---

## Engineering Checks

- **Benchmark** (`benchmarks/benchmark_charges.py`): the production billing query against pandas and row-by-row Python. Once the time to fetch the data is counted, the in-database query is the fastest (2.75 s for 2M rows, against 13 s for pandas and 19 s row by row), and it avoids holding millions of rows in the web server's memory. Details: [`benchmarks/results.md`](benchmarks/results.md).
- **Tests** (`pytest`): unit tests for every rate type and slab boundary, a parity test showing that the PostgreSQL query and an independent Python implementation agree to the paisa, and behavioural tests for each model.
- **Docker**: `docker compose up --build` starts PostgreSQL, loads demo data, trains the models and serves the app.

---

## Technology Stack

| Area | Tools |
|---|---|
| Backend | Python, Django, PostgreSQL (CTEs, JOINs, indexed tables) |
| Data processing | pandas, NumPy, OpenPyXL, PyArrow (Parquet history) |
| Machine learning | scikit-learn (K-Means, Isolation Forest, gradient boosting, PCA), statsmodels (Holt-Winters) |
| Generative AI | Ollama with `llama3.2`, run locally |
| Visualisation | Plotly, Matplotlib |
| Reporting | xhtml2pdf (PDF invoices), SMTP email |
| Frontend | Bootstrap 5, Font Awesome, HTML/CSS/JavaScript |
| Quality and deployment | pytest, Docker, Docker Compose |

---

## Installation

### Quick start with Docker (synthetic demo data)

```bash
docker compose up --build
# The first start generates data and trains the models (about 3–4 minutes).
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

# Email (optional; without a password, emails are saved to sent_emails/ instead of sent)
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

---

## Emailing Invoices and Drafting with AI

**PDF Generation → Send Email** emails a company's invoice PDF (the same file as *Download PDF*). To send through Gmail, create an [App Password](https://myaccount.google.com/apppasswords) and put it in `EMAIL_HOST_PASSWORD` in your `.env` file. Check the setup with `python manage.py send_test_email you@example.com`. Without a password, nothing is sent: each email is saved as a file in `sent_emails/`, so the feature can be demonstrated safely.

The email dialog has a **Draft with AI** button:

```
invoice figures (same code path as the PDF) ─┐
customer segment + growth (K-Means)          ├─► aggregated facts ─► local LLM ─► number check ─► person reviews ─► Send
anomaly alerts for the month (Isolation F.)  ┘
```

To enable it, install [Ollama](https://ollama.com) and run `ollama pull llama3.2` once. From Docker, set `OLLAMA_URL=http://host.docker.internal:11434`.

---

## Limitations and Future Work

**Limitations**

- Results on synthetic data validate the methods, not real-world accuracy. On real history, only aggregate metrics should be reported.
- Eid dates are approximate (they depend on moon sighting) and must be extended each year in `ml/config.py`.
- Forecast intervals are derived from six backtest months, so they are coarse.
- There is no role-based access control yet; security currently relies on login, session timeouts and CSRF protection.

**Planned work**

- Retrain the models automatically after each upload
- Role-based access control
- A REST API for billing and forecast outputs
- Query caching and connection pooling for larger volumes

---

## License

© 2026 Syeda Nimra Fatima. **All rights reserved.**

This code is shared for viewing and evaluation only. It may not be copied, modified, distributed or used, in whole or in part, without my prior written permission. To request permission, email inimrasyed@gmail.com. Full terms are in [`LICENSE`](LICENSE).

---

## Contact

Syeda Nimra Fatima
inimrasyed@gmail.com
GitHub: [SyedaNimraFatima](https://github.com/SyedaNimraFatima)
