"""Transaction anomaly detection with Isolation Forest.

Deployment framing: when a new month is uploaded, every transaction is scored
against the behaviour of the *same company* in previous months. Features are
deliberately relative to each company's own history, so a PKR 5m pay order is
normal for a corporate but unusual for a small retailer.

Features (all computed from prior months only - no leakage from the month
being scored):

* ``amount_z``         robust z-score of log(amount) vs the company's history
                       for that product (median / MAD), upper side only.
* ``product_rarity``   -log of how often the company used this product before.
* ``day_volume_ratio`` log of the company's transaction count that day over its
                       usual count for that kind of day (salary window or not),
                       excess only.
* ``near_duplicates``  log count of same-company, same-day, same-product
                       transactions within ~3% of this amount (batch / double
                       posting signature).

Baseline for comparison: the classic rule ``|amount_z| > 3.5``.
On synthetic data, injected anomalies give a ground truth, so both are scored
with ROC-AUC, average precision and precision/recall at the alert budget.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, roc_auc_score

from . import config

FEATURES = ["amount_z", "product_rarity", "day_volume_ratio", "near_duplicates"]
FEATURE_LABELS = {
    "amount_z": "Unusual amount for this company/product",
    "product_rarity": "Product this company rarely uses",
    "day_volume_ratio": "Unusual number of transactions that day",
    "near_duplicates": "Many near-identical transactions (possible duplicate batch)",
}


def _prep(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["transaction_date"] = pd.to_datetime(df["transaction_date"]).dt.normalize()
    df["log_amount"] = np.log(pd.to_numeric(df["amount"], errors="coerce").clip(lower=1))
    dim = df["transaction_date"].dt.days_in_month
    day = df["transaction_date"].dt.day
    df["salary"] = ((day >= dim - 4) | (day <= 1)).astype(int)
    return df


def build_features(hist: pd.DataFrame, cur: pd.DataFrame) -> pd.DataFrame:
    """Score-month features for ``cur`` using baselines learned from ``hist``."""
    hist, cur = _prep(hist), _prep(cur)

    # amount baseline per company x product (fallback: company, then global)
    cp = hist.groupby(["company_code", "payment_mode"])["log_amount"]
    base = pd.DataFrame({"med": cp.median(), "n": cp.size()})
    base["mad"] = (hist["log_amount"] - cp.transform("median")).abs().groupby(
        [hist["company_code"], hist["payment_mode"]]).median()
    comp = hist.groupby("company_code")["log_amount"].agg(["median", "std"])
    cur = cur.join(base, on=["company_code", "payment_mode"])
    cur = cur.join(comp.rename(columns={"median": "c_med", "std": "c_std"}), on="company_code")
    scale = (1.4826 * cur["mad"]).where(cur["n"] >= 5)
    med = cur["med"].where(cur["n"] >= 5, cur["c_med"])
    scale = scale.fillna(cur["c_std"]).fillna(hist["log_amount"].std()).clip(lower=0.15)
    med = med.fillna(hist["log_amount"].median())
    cur["amount_z_raw"] = (cur["log_amount"] - med) / scale
    # one-sided: unusually *small* amounts are not a billing risk
    cur["amount_z"] = cur["amount_z_raw"].clip(lower=0)
    cur["typical_amount"] = np.exp(med)

    # product rarity
    share = hist.groupby("company_code")["payment_mode"].value_counts(normalize=True).rename("p_share")
    cur = cur.join(share, on=["company_code", "payment_mode"])
    cur["p_share"] = cur["p_share"].fillna(0)
    cur["product_rarity"] = -np.log(cur["p_share"] + 1e-3)

    # daily volume vs the company's usual for this type of day
    hd = hist.groupby(["company_code", "transaction_date", "salary"]).size().rename("cnt").reset_index()
    usual = hd.groupby(["company_code", "salary"])["cnt"].median().rename("usual_daily")
    cd = cur.groupby(["company_code", "transaction_date"]).size().rename("day_count")
    cur = cur.join(cd, on=["company_code", "transaction_date"])
    cur = cur.join(usual, on=["company_code", "salary"])
    cur["usual_daily"] = cur["usual_daily"].fillna(1)
    # one-sided: quiet days (holidays, weekends) are expected, only excess matters
    cur["day_volume_ratio"] = np.log(cur["day_count"] / cur["usual_daily"]).clip(lower=0)

    # near-duplicate amounts in the same company/day/product
    cur["amt_bin"] = np.floor(cur["log_amount"] / 0.03).astype(int)
    keys = ["company_code", "transaction_date", "payment_mode"]
    a = cur.groupby(keys + ["amt_bin"]).size().rename("b0")
    cur = cur.join(a, on=keys + ["amt_bin"])
    for off, name in ((-1, "bm"), (1, "bp")):
        shifted = a.copy()
        shifted.index = shifted.index.set_levels(shifted.index.levels[-1] - off, level=-1)
        cur = cur.join(shifted.rename(name), on=keys + ["amt_bin"])
    cur["near_duplicates"] = np.log1p(cur[["b0", "bm", "bp"]].fillna(0).sum(axis=1) - 1)
    return cur


def _fit_forest(train_feats: pd.DataFrame, contamination: float) -> IsolationForest:
    X = train_feats[FEATURES].to_numpy()
    if len(X) > 300_000:
        X = X[np.random.default_rng(config.RANDOM_STATE).choice(len(X), 300_000, replace=False)]
    return IsolationForest(n_estimators=300, max_samples=1024, contamination=contamination,
                           random_state=config.RANDOM_STATE, n_jobs=-1).fit(X)


def _reason(row, stats) -> str:
    contrib = {f: abs((row[f] - stats.loc["mean", f]) / (stats.loc["std", f] or 1)) for f in FEATURES}
    top = max(contrib, key=contrib.get)
    if top == "amount_z":
        mult = row["amount"] / max(row["typical_amount"], 1)
        return f"Amount is {mult:,.1f}x this company's typical {row['payment_mode']} ticket"
    if top == "product_rarity":
        return f"Company rarely uses {row['payment_mode']} ({row['p_share']:.1%} of its history)"
    if top == "day_volume_ratio":
        return f"{int(row['day_count'])} transactions that day vs a usual {row['usual_daily']:.0f}"
    return f"{int(np.expm1(row['near_duplicates']) + 1)} near-identical {row['payment_mode']} amounts the same day"


def score_month(tx: pd.DataFrame, month: pd.Period, contamination: float = 0.005,
                train_months: int = 6) -> pd.DataFrame:
    """Train on the ``train_months`` before ``month`` and score ``month``."""
    per = pd.to_datetime(tx["transaction_date"]).dt.to_period("M")
    hist = tx[(per < month) & (per >= month - train_months)]
    cur = tx[per == month]
    # forest is trained on feature vectors of the most recent history month,
    # computed against the months before it - the same way scoring works
    prev = month - 1
    p_hist = tx[(per < prev) & (per >= prev - train_months)]
    p_cur = tx[per == prev]
    forest = _fit_forest(build_features(p_hist, p_cur), contamination)

    feats = build_features(hist, cur)
    feats["score"] = -forest.score_samples(feats[FEATURES].to_numpy())
    threshold = np.quantile(feats["score"], 1 - contamination)
    feats["flag_iforest"] = feats["score"] >= threshold
    feats["flag_rule"] = feats["amount_z_raw"].abs() > 3.5
    return feats


def _metrics(y, score, flag) -> dict:
    tp = int((flag & y).sum())
    return {
        "roc_auc": float(roc_auc_score(y, score)) if y.any() and (~y).any() else None,
        "average_precision": float(average_precision_score(y, score)) if y.any() else None,
        "alerts": int(flag.sum()), "true_positives": tp,
        "precision": float(tp / flag.sum()) if flag.sum() else 0.0,
        "recall": float(tp / y.sum()) if y.sum() else None,
    }


def run(tx: pd.DataFrame, eval_months: int = 6, contamination: float = 0.005, top_n: int = 50) -> dict:
    tx = tx.copy()
    months = pd.to_datetime(tx["transaction_date"]).dt.to_period("M").sort_values().unique()
    latest = months[-1]
    out: dict = {"month": str(latest), "contamination": contamination, "features": FEATURES}

    has_truth = "is_anomaly" in tx.columns
    if has_truth:
        evals = []
        for m in months[-eval_months:]:
            f = score_month(tx, m, contamination)
            f["month"] = str(m)
            evals.append(f[["month", "is_anomaly", "anomaly_type", "score", "amount_z_raw",
                            "flag_iforest", "flag_rule"]])
        ev = pd.concat(evals, ignore_index=True)
        y = ev["is_anomaly"].astype(bool).to_numpy()
        out["evaluation"] = {
            "months": [str(m) for m in months[-eval_months:]],
            "n_transactions": int(len(ev)), "n_true_anomalies": int(y.sum()),
            "isolation_forest": _metrics(y, ev["score"].to_numpy(), ev["flag_iforest"].to_numpy()),
            "zscore_rule": _metrics(y, ev["amount_z_raw"].abs().to_numpy(), ev["flag_rule"].to_numpy()),
            "recall_by_type": {
                t: {"isolation_forest": float(g["flag_iforest"].mean()), "zscore_rule": float(g["flag_rule"].mean()),
                    "n": int(len(g))}
                for t, g in ev[ev["is_anomaly"]].groupby("anomaly_type")
            },
        }

    feats = score_month(tx, latest, contamination)
    stats = feats[FEATURES].agg(["mean", "std"])
    # Group flagged rows into alerts (one per company / day / product), so a
    # burst of 80 near-identical payments is one alert, not 80.
    flagged = feats[feats["flag_iforest"]].sort_values("score", ascending=False)
    keys = ["company_code", "transaction_date", "payment_mode"]
    lead = flagged.drop_duplicates(keys).head(top_n).copy()
    agg = flagged.groupby(keys).agg(n_transactions=("score", "size"), alert_amount=("amount", "sum"))
    lead = lead.join(agg, on=keys)
    lead["reason"] = [_reason(r, stats) for _, r in lead.iterrows()]
    cols = ["referemce_number", "company_code", "company_name", "payment_mode", "transaction_date",
            "amount", "typical_amount", "n_transactions", "alert_amount", "score", "reason"] + FEATURES
    if has_truth:
        cols += ["is_anomaly", "anomaly_type"]
    top = lead[cols]
    top["transaction_date"] = top["transaction_date"].dt.strftime("%Y-%m-%d")
    out["n_alerts"] = int(flagged.drop_duplicates(keys).shape[0])
    out["n_scored"] = int(len(feats))
    out["n_flagged"] = int(feats["flag_iforest"].sum())
    out["flagged_amount"] = float(feats.loc[feats["flag_iforest"], "amount"].sum())
    out["score_hist"] = np.histogram(feats["score"], bins=40)[0].tolist()
    out["score_bins"] = np.histogram(feats["score"], bins=40)[1].round(4).tolist()
    out["threshold"] = float(np.quantile(feats["score"], 1 - contamination))
    out["top"] = top.round(4).to_dict("records")
    return out
