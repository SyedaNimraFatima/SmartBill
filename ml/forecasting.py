"""Next-month transaction forecasting per product.

Target: daily transaction count and daily amount (PKR) for each product, summed
to a monthly forecast for the month after the latest data.

Three candidates are compared with a rolling-origin backtest (train on
everything before month M, forecast all of month M, repeat for the last N
months) and the best one per product/target is used for the live forecast:

* ``seasonal_naive`` - each weekday repeats its average over the last 4 weeks.
  This is the baseline any model has to beat.
* ``ets``            - Holt-Winters exponential smoothing fitted on *daily*
  values (local level, weekly seasonality). Kept on purpose as a documented
  failure: it carries the month-end salary spike forward (see ``_fc_ets``).
* ``ets_monthly``    - the fix: Holt-Winters (damped additive trend) fitted on
  *monthly totals* (how much), spread over the days with the calendar day
  shape learned by ``GBMCalendar`` (when). Monthly totals have no salary
  spike to extrapolate.
* ``gbm_calendar``   - a two-level model: a trend + same-month-last-year
  model of the monthly total, distributed over days by gradient-boosted trees
  trained on calendar features (weekday, day of month, salary window, days to
  month end, pre-Eid window, Eid holiday). Captures the month-end and Eid
  effects that a weekly-seasonal model cannot.

Monthly prediction intervals are empirical: the 80% interval is the point
forecast +/- the 80th percentile of the absolute percentage errors the same
model made on monthly totals in the backtest.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression

from . import config

TARGETS = {"count": "Transactions", "amount": "Amount (PKR)"}
MODELS = ["seasonal_naive", "ets", "ets_monthly", "gbm_calendar"]
MODEL_LABELS = {
    "seasonal_naive": "Seasonal naive (baseline)",
    "ets": "Holt-Winters, daily",
    "ets_monthly": "Holt-Winters, monthly totals",
    "gbm_calendar": "Gradient boosting + calendar",
}


# ---------------------------------------------------------------- data prep
def daily_series(tx: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """{target: DataFrame[date x product]} with zero-filled missing days."""
    df = tx[["transaction_date", "payment_mode", "amount"]].copy()
    df["date"] = pd.to_datetime(df["transaction_date"]).dt.normalize()
    idx = pd.date_range(df["date"].min(), df["date"].max(), freq="D")
    out = {}
    g = df.groupby(["date", "payment_mode"])
    out["count"] = g.size().unstack(fill_value=0).reindex(idx, fill_value=0)
    out["amount"] = g["amount"].sum().unstack(fill_value=0).reindex(idx, fill_value=0)
    for k in out:
        out[k] = out[k].reindex(columns=[p for p in config.PRODUCTS if p in out[k].columns])
    return out


def calendar_features(dates: pd.DatetimeIndex, t0: pd.Timestamp) -> pd.DataFrame:
    eids = pd.to_datetime(config.EID_DATES).values
    d = dates.values[:, None]
    delta = (eids[None, :] - d).astype("timedelta64[D]").astype(int)
    to_next = np.where(delta >= 0, delta, 999).min(axis=1)
    since_last = np.where(delta <= 0, -delta, 999).min(axis=1)
    dim = dates.days_in_month
    return pd.DataFrame({
        "t": (dates - t0).days,
        "dow": dates.dayofweek,
        "dom": dates.day,
        "days_to_month_end": dim - dates.day,
        "salary_window": ((dates.day >= dim - 4) | (dates.day <= 1)).astype(int),
        "month": dates.month,
        "pre_eid": ((to_next >= 1) & (to_next <= 7)).astype(int),
        "eid_holiday": (since_last <= 2).astype(int),
    }, index=dates)


# ------------------------------------------------------------------ models
def _fc_seasonal_naive(y: pd.Series, horizon: pd.DatetimeIndex) -> np.ndarray:
    last = y.iloc[-28:]
    prof = last.groupby(last.index.dayofweek).mean()
    return horizon.dayofweek.map(prof).fillna(last.mean()).to_numpy(float)


def _complete_months(y: pd.Series) -> pd.Series:
    """Monthly totals, keeping only calendar months that have every day."""
    per = y.index.to_period("M")
    monthly = y.groupby(per).sum()
    days = y.groupby(per).size()
    return monthly[days == monthly.index.days_in_month]


def _fc_ets(y: pd.Series, horizon: pd.DatetimeIndex) -> np.ndarray:
    """Holt-Winters on *daily* values: local level + additive weekly seasonality, log1p.

    This is the version that fails (30-150% monthly error in the backtest).
    Every training window ends on the month-end salary peak, and a local-level
    model treats that latest level as the new normal, so it forecasts a whole
    month at peak volume. Kept in the comparison because the failure is what
    motivated ``ets_monthly`` and the calendar-aware ``GBMCalendar``.
    """
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    z = np.log1p(y.clip(lower=0).to_numpy(float))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(z, trend=None, seasonal="add", seasonal_periods=7,
                                   initialization_method="estimated").fit()
        pred = fit.forecast(len(horizon))
    return np.expm1(pred).clip(min=0)


def _fc_ets_monthly(y: pd.Series, horizon: pd.DatetimeIndex) -> np.ndarray:
    """Holt-Winters on *monthly totals* (the fix for ``_fc_ets``).

    Fits exponential smoothing with a damped additive trend on log monthly
    totals, so the month-end spike is inside each total instead of being the
    last data point. A yearly seasonal term needs at least two full years of
    training months, which the backtest windows do not have, so it is left out
    (the same model is then used in the backtest and the live forecast).
    The monthly total is spread over the days with the calendar day shape
    (weekday, month-end salary window, Eid) learned by ``GBMCalendar``, so the
    monthly-total error measures Holt-Winters alone.
    """
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    monthly = _complete_months(y.clip(lower=0).astype(float))
    target = horizon[0].to_period("M")
    if len(monthly) < 4:   # too short to fit a trend: fall back to the baseline
        return _fc_seasonal_naive(y, horizon)
    z = np.log(monthly.to_numpy(float).clip(min=1))
    steps = max((target - monthly.index[-1]).n, 1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(z, trend="add", damped_trend=True,
                                   initialization_method="estimated").fit()
        total = float(np.exp(fit.forecast(steps)[-1]))
    # spread the month's total over its days; a shorter horizon gets its share
    full = pd.date_range(target.start_time, target.end_time.normalize(), freq="D")
    shape = GBMCalendar(quantiles=()).fit_shape(y).day_shape(full)
    by_day = pd.Series(shape / shape.sum() * total, index=full)
    return by_day.reindex(horizon).fillna(0).to_numpy(float)


class GBMCalendar:
    """Two-level model: *how much* happens next month x *when* in the month.

    1. Monthly level - log monthly totals are regressed on a linear trend over
       the last ``trend_months`` complete months; if the same calendar month
       exists a year earlier, half of that month's deviation from its own trend
       is added back (captures e.g. the June fiscal-year-end push).
    2. Daily shape - gradient-boosted trees learn each day's log deviation from
       its month's mean daily level from calendar features (weekday, day of
       month, salary window, days to month end, pre-Eid, Eid holiday).
       Quantile versions of the same model give daily 10-90% bands.
    """

    FEATURES = ["dow", "dom", "days_to_month_end", "salary_window", "pre_eid", "eid_holiday"]

    def __init__(self, trend_months: int = 12, quantiles=(0.1, 0.9)):
        self.trend_months = trend_months
        self.quantiles = quantiles

    def fit(self, y: pd.Series):
        y = y.clip(lower=0).astype(float)
        self.monthly = _complete_months(y)   # complete months only
        return self.fit_shape(y)

    def fit_shape(self, y: pd.Series):
        """Fit only level 2, the daily calendar shape (also reused by ``_fc_ets_monthly``)."""
        y = y.clip(lower=0).astype(float)
        per = y.index.to_period("M")
        self.mean_daily = np.log1p(y).groupby(per).transform("mean")
        X = calendar_features(y.index, y.index[0])[self.FEATURES]
        dev = np.log1p(y) - self.mean_daily
        common = dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                      min_samples_leaf=10, random_state=config.RANDOM_STATE)
        self.shape = HistGradientBoostingRegressor(**common).fit(X, dev)
        self.qs = {q: HistGradientBoostingRegressor(loss="quantile", quantile=q, **common).fit(X, dev)
                   for q in self.quantiles}
        return self

    def _monthly_level(self, month: pd.Period) -> float:
        m = self.monthly.iloc[-self.trend_months:]
        idx = np.array([(p - m.index[0]).n for p in m.index], dtype=float)
        z = np.log(m.to_numpy().clip(min=1))
        b, a = np.polyfit(idx, z, 1) if len(m) >= 3 else (0.0, z.mean())
        level = a + b * (month - m.index[0]).n
        ly = month - 12
        if ly in self.monthly.index:
            full = self.monthly
            fidx = np.array([(p - full.index[0]).n for p in full.index], dtype=float)
            fb, fa = np.polyfit(fidx, np.log(full.to_numpy().clip(min=1)), 1)
            level += 0.5 * (np.log(max(full[ly], 1)) - (fa + fb * (ly - full.index[0]).n))
        return float(np.exp(level))

    def day_shape(self, days: pd.DatetimeIndex) -> np.ndarray:
        """Relative volume of each day (unnormalised) from the calendar shape model."""
        return np.exp(self.shape.predict(calendar_features(days, days[0])[self.FEATURES]))

    def predict(self, horizon: pd.DatetimeIndex, quantile=None) -> np.ndarray:
        X = calendar_features(horizon, horizon[0])[self.FEATURES]
        model = self.shape if quantile is None else self.qs[quantile]
        shape = np.exp(self.shape.predict(X))
        raw = np.exp(model.predict(X))
        total = self._monthly_level(horizon[0].to_period("M"))
        return (raw / shape.sum() * total).clip(min=0)


def _forecast(model: str, y: pd.Series, horizon: pd.DatetimeIndex) -> np.ndarray:
    if model == "seasonal_naive":
        return _fc_seasonal_naive(y, horizon)
    if model == "ets":
        return _fc_ets(y, horizon)
    if model == "ets_monthly":
        return _fc_ets_monthly(y, horizon)
    return GBMCalendar().fit(y).predict(horizon)


# ----------------------------------------------------------------- backtest
def backtest(series: pd.DataFrame, n_months: int = 6) -> pd.DataFrame:
    """Rolling-origin evaluation. One row per (product, model, month)."""
    months = series.index.to_period("M").unique()
    # only evaluate on complete months, keep >= 12 months of training data
    test_months = [m for m in months[-n_months:] if months.get_loc(m) >= 12]
    rows = []
    for prod in series.columns:
        y = series[prod]
        for m in test_months:
            train = y[y.index < m.start_time]
            test = y[(y.index >= m.start_time) & (y.index <= m.end_time)]
            for model in MODELS:
                pred = _forecast(model, train, test.index)
                actual_total, pred_total = test.sum(), pred.sum()
                rows.append({
                    "product": prod, "model": model, "month": str(m),
                    "actual": float(actual_total), "forecast": float(pred_total),
                    "month_ape": float(abs(pred_total - actual_total) / max(actual_total, 1)),
                    "month_error": float((pred_total - actual_total) / max(actual_total, 1)),
                    "daily_wape": float(np.abs(pred - test.to_numpy()).sum() / max(test.sum(), 1)),
                })
    return pd.DataFrame(rows)


def summarise_backtest(bt: pd.DataFrame) -> pd.DataFrame:
    return (bt.groupby(["product", "model"])
              .agg(month_mape=("month_ape", "mean"), daily_wape=("daily_wape", "mean"))
              .reset_index())


# --------------------------------------------------------------- live run
def run(tx: pd.DataFrame, n_backtest_months: int = 6, history_days: int = 120) -> dict:
    series = daily_series(tx)
    last_day = series["count"].index.max()
    # forecast the calendar month after the latest data
    next_month = last_day.to_period("M") + 1
    horizon = pd.date_range(next_month.start_time, next_month.end_time.normalize(), freq="D")

    result = {"horizon_month": str(next_month), "targets": {}, "backtest_months": None}
    for target, s in series.items():
        bt = backtest(s, n_backtest_months)
        summ = summarise_backtest(bt)
        result["backtest_months"] = sorted(bt["month"].unique().tolist())
        tgt = {}
        for prod in s.columns:
            ps = summ[summ["product"] == prod].set_index("model")
            best = ps["month_mape"].idxmin()
            errs = bt[(bt["product"] == prod) & (bt["model"] == best)]["month_ape"]
            q80 = float(np.quantile(errs, 0.8)) if len(errs) else 0.1

            y = s[prod]
            if best == "gbm_calendar":
                gbm = GBMCalendar().fit(y)
                daily = gbm.predict(horizon)
                band_lo, band_hi = gbm.predict(horizon, 0.1), gbm.predict(horizon, 0.9)
            else:
                daily = _forecast(best, y, horizon)
                band_lo, band_hi = daily * (1 - q80), daily * (1 + q80)
            total = float(daily.sum())
            lo, hi = total * (1 - q80), total * (1 + q80)
            last_month = y[y.index.to_period("M") == y.index.max().to_period("M")].sum()
            monthly_hist = y.groupby(y.index.to_period("M")).sum()

            tgt[prod] = {
                "model": best,
                "model_label": MODEL_LABELS[best],
                "forecast_total": total,
                "interval_80": [lo, hi],
                "last_month_actual": float(last_month),
                "change_vs_last_month": float(total / last_month - 1) if last_month else None,
                "history": {"dates": [d.strftime("%Y-%m-%d") for d in y.index[-history_days:]],
                            "values": y.iloc[-history_days:].round(2).tolist()},
                "forecast": {"dates": [d.strftime("%Y-%m-%d") for d in horizon],
                             "values": np.round(daily, 2).tolist(),
                             "lo": np.round(np.minimum(band_lo, daily), 2).tolist(),
                             "hi": np.round(np.maximum(band_hi, daily), 2).tolist()},
                "monthly_history": {"months": [str(m) for m in monthly_hist.index],
                                    "values": monthly_hist.round(2).tolist()},
                "backtest": {m: {"month_mape": float(ps.loc[m, "month_mape"]),
                                 "daily_wape": float(ps.loc[m, "daily_wape"])} for m in ps.index},
                "backtest_detail": bt[(bt["product"] == prod)].to_dict("records"),
            }
        result["targets"][target] = tgt
    return result
