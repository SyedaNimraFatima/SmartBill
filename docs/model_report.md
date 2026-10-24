# SmartBill - ML model report

_Generated 2026-10-24T11:25:45+00:00 from **synthetic** data: 1,995,198 transactions, 150 companies, 24 months (2024-10-01 to 2026-09-30). Pipeline runtime 159s._

> These numbers come from the synthetic generator (`ml/synthetic.py`). They show the pipeline works and that each model recovers structure that is known to be in the data; they are **not** claims about performance on the real bank data.

## 1. Transaction volume forecasting

Forecast month: **2026-10**. Rolling-origin backtest over 2026-04, 2026-05, 2026-06, 2026-07, 2026-08, 2026-09: train on all data before each month, forecast the whole month.

![forecast](images/forecast.png)

![backtest](images/forecast_backtest.png)

**Monthly-total MAPE - Transactions** (lower is better; selected model in bold)

| Product | Seasonal naive (baseline) | Holt-Winters, daily | Holt-Winters, monthly totals | Gradient boosting + calendar | Forecast | 80% interval |
|---|---:|---:|---:|---:|---:|---:|
| IBFT | 6.7% | 148.4% | 2.7% | **2.0%** | 62,403 | 61,300 - 63,506 |
| COC | 3.5% | 30.1% | 1.6% | **1.4%** | 25,668 | 25,199 - 26,136 |
| BCHQ | 6.9% | 96.6% | **2.4%** | 2.5% | 6,196 | 6,049 - 6,342 |
| CHEQUE OUTSOURCING | 7.8% | 75.1% | 3.5% | **3.4%** | 4,198 | 4,048 - 4,348 |

**Monthly-total MAPE - Amount (PKR)** (lower is better; selected model in bold)

| Product | Seasonal naive (baseline) | Holt-Winters, daily | Holt-Winters, monthly totals | Gradient boosting + calendar | Forecast | 80% interval |
|---|---:|---:|---:|---:|---:|---:|
| IBFT | 6.6% | 149.1% | 3.1% | **2.2%** | 2,306,263,132 | 2,236,636,074 - 2,375,890,190 |
| COC | 4.0% | 33.8% | 1.8% | **1.7%** | 1,668,087,236 | 1,627,134,778 - 1,709,039,695 |
| BCHQ | 8.8% | 78.2% | **3.5%** | 3.6% | 2,690,924,066 | 2,632,726,414 - 2,749,121,717 |
| CHEQUE OUTSOURCING | 8.5% | 66.3% | 5.0% | **4.5%** | 1,139,280,025 | 1,080,893,721 - 1,197,666,329 |

**Why Holt-Winters fails on daily data, and the fix.** Holt-Winters fitted on daily values fails here because it extrapolates the month-end salary spike: every training window ends on that peak, and the model treats the latest level as the new normal, so it forecasts a whole month at peak volume. This motivated the calendar-aware gradient boosting model, which separates *how much* (monthly level) from *when* (daily shape). The same lesson fixes Holt-Winters: fitted on monthly totals, where the spike sits inside each total instead of being the last data point, its error drops to the low single digits. Each product uses whichever model had the lowest backtest error.

## 2. Customer segmentation

Features (10): `log_txn_per_month`, `log_avg_ticket`, `share_ibft`, `share_coc`, `share_bchq`, `share_cheque`, `active_month_ratio`, `growth`, `month_end_share`, `volatility`. Standardised, K-Means with k=2..8, k chosen by silhouette score (**k=4**, silhouette 0.62).

![segments](images/segments.png)

| Segment | Companies | Share of amount | Txn / month | Avg ticket (PKR) | Growth / month |
|---|---:|---:|---:|---:|---:|
| High-volume IBFT users (month-end payroll) | 47 | 52.0% | 1,295 | 58,851 | +3.2% |
| High-volume cash-counter users | 36 | 27.0% | 723 | 71,771 | +0.4% |
| Mid-volume cheque & pay-order users | 27 | 20.6% | 86 | 659,226 | +0.8% |
| Low-volume mixed-product users (irregular) | 40 | 0.5% | 9 | 89,914 | -0.6% |

**Check against the generator's hidden personas** (5 personas): ARI 0.88, NMI 0.93 at the chosen k. The best ARI over all k is 0.89 at k=6.

![k](images/segments_k.png)

| Segment \ hidden persona | Cash-heavy retail | Corporate cheque user | Fast-growing digital | Occasional user | Payroll disburser |
|---|---:|---:|---:|---:|---:|
| High-volume IBFT users (month-end payroll) | 0 | 0 | 15 | 0 | 32 |
| High-volume cash-counter users | 36 | 0 | 0 | 0 | 0 |
| Low-volume mixed-product users (irregular) | 0 | 0 | 0 | 40 | 0 |
| Mid-volume cheque & pay-order users | 0 | 27 | 0 | 0 | 0 |

## 3. Anomaly detection

Isolation Forest on four company-relative features (amount vs the company's own history, product rarity, excess daily volume, near-duplicate amounts), trained on the previous month and applied to the new month. Alert budget: top 0.5% of transactions.

Evaluated on 563,783 transactions over 6 months with 995 injected anomalies.

| Method | ROC-AUC | Average precision | Precision | Recall |
|---|---:|---:|---:|---:|
| Baseline: robust z-score > 3.5 | 0.550 | 0.225 | 40.8% | 22.8% |
| Isolation Forest | 0.995 | 0.559 | 31.6% | 89.7% |

**Recall by anomaly type**

| Type | n | z-score rule | Isolation Forest |
|---|---:|---:|---:|
| amount_spike | 167 | 100% | 85% |
| burst | 763 | 0% | 90% |
| unusual_product | 65 | 92% | 100% |

The z-score rule only sees amounts, so it catches every amount spike but none of the duplicate-style bursts. Isolation Forest trades a little amount-spike recall for catching bursts and unusual products. Precision is limited partly because genuinely extreme but un-injected transactions also get flagged - in production these are exactly what an analyst would review.

Latest month (2026-09): 96,527 transactions scored, 483 flagged, grouped into 309 alerts.

## Limitations

- Synthetic results validate the method, not real-world accuracy; rerun on real history (`manage.py ml_import_history`) and report aggregate metrics only.
- Eid dates are approximate (moon sighting) and must be extended each year in `ml/config.py`.
- Forecast intervals are empirical from 6 backtest months, so they are coarse.
- Segments are re-fitted on each run; names are generated from centroids, so the same company can move segment as its behaviour changes - by design.
