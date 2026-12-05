"""Behavioural tests for the ML layer on a small synthetic dataset."""
import numpy as np
import pandas as pd

from ml import anomaly, config, forecasting, history, segmentation, synthetic


def test_generator_is_deterministic_and_in_upload_format():
    a = synthetic.generate(n_companies=5, months=2, seed=1)[0]
    b = synthetic.generate(n_companies=5, months=2, seed=1)[0]
    pd.testing.assert_frame_equal(a, b)
    assert list(a.columns[:len(config.UPLOAD_COLUMNS)]) == config.UPLOAD_COLUMNS
    assert a["referemce_number"].is_unique
    assert set(a["payment_mode"]) <= set(config.PRODUCTS)


def test_every_transaction_has_a_charge_config(small_data):
    tx, _, details, _ = small_data
    pairs = set(zip(details.co_code, details.products))
    assert set(zip(tx.company_code, tx.payment_mode)) <= pairs  # upload view would reject otherwise


def test_history_normalise_matches_upload_view_rules():
    raw = pd.DataFrame({c: ["x", "x", "x"] for c in config.UPLOAD_COLUMNS})
    raw.columns = [c.upper().replace("_", " ") for c in raw.columns]   # messy headers
    raw["PAYMENT MODE"] = ["PO", "CASH", "RTGS"]
    raw["REFEREMCE NUMBER"] = ["1", "2", "3"]
    raw["AMOUNT"] = [1, 2, 3]
    out = history.normalise(raw)
    assert list(out["payment_mode"]) == ["BCHQ", "COC"]   # mapped, RTGS dropped


def test_history_roundtrip(tmp_path, small_data):
    tx = small_data[0]
    month = tx[tx["publish_date"] == tx["publish_date"].max()][config.UPLOAD_COLUMNS]
    path = history.save_month(month, tmp_path)
    assert path.name == "2026-09.parquet"
    assert len(history.load_history(tmp_path)) == len(month)


def test_forecast_beats_naive_baseline_on_average(small_data):
    tx = small_data[0]
    s = forecasting.daily_series(tx)["count"]
    summ = forecasting.summarise_backtest(forecasting.backtest(s, n_months=3)).groupby("model")["month_mape"].mean()
    assert np.isfinite(summ).all()
    assert summ["gbm_calendar"] < summ["seasonal_naive"]


def test_segmentation_recovers_personas(small_data):
    tx, companies, _, _ = small_data
    out = segmentation.run(tx[~tx.is_anomaly], companies)
    assert 2 <= out["k"] <= 8
    assert sum(s["size"] for s in out["segments"]) == tx["company_code"].nunique()
    assert out["ground_truth_eval"]["adjusted_rand_index"] > 0.5


def test_isolation_forest_outperforms_zscore_rule(small_data):
    tx = small_data[0]
    out = anomaly.run(tx, eval_months=2)
    e = out["evaluation"]
    assert e["isolation_forest"]["roc_auc"] > 0.9
    assert e["isolation_forest"]["recall"] > e["zscore_rule"]["recall"]
    assert out["top"] and all(r["reason"] for r in out["top"])


def test_monthly_holt_winters_fixes_the_daily_version(small_data):
    """Fitting Holt-Winters on monthly totals removes the month-end-spike failure."""
    tx = small_data[0]
    s = forecasting.daily_series(tx)["count"]
    summ = forecasting.summarise_backtest(forecasting.backtest(s, n_months=3)).groupby("model")["month_mape"].mean()
    assert summ["ets_monthly"] < summ["ets"]
    assert summ["ets_monthly"] < summ["seasonal_naive"]


def test_report_text_is_written_from_the_results():
    from ml import pipeline
    e = {"isolation_forest": {"precision": 0.316},
         "recall_by_type": {"amount_spike": {"zscore_rule": 1.0, "isolation_forest": 0.85},
                            "burst": {"zscore_rule": 0.0, "isolation_forest": 0.9}}}
    text = pipeline._anomaly_summary(e)
    assert "Isolation Forest has higher recall on burst (90% vs 0%)." in text
    assert "The z-score rule has higher recall on amount spike (100% vs 85%)." in text
    assert "32%" in text


def test_benchmark_summary_follows_the_timings():
    import pytest
    pytest.importorskip("psycopg2")
    from benchmarks import benchmark_charges as bc
    rows = [{"rows": 1_000_000, "postgres_sql_s": 2.4, "pandas_s": 0.7, "pandas_incl_fetch_s": 6.6,
             "max_abs_diff_pkr": 0.01}]
    text = bc._summary(rows)
    assert "pandas on data already in memory is fastest" in text and "2.8x faster" in text
    rows[0]["pandas_incl_fetch_s"] = 1.0
    assert "faster" not in bc._summary(rows)
