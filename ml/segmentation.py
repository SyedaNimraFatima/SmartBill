"""Customer segmentation with K-Means.

Each company is described by behavioural features computed from its
transaction history (volume, ticket size, product mix, regularity, growth,
month-end concentration). Features are log-transformed where skewed and
standardised; K-Means is run for k = 2..8 and k is chosen by silhouette score.
Segments are then named automatically from their centroids so the labels stay
meaningful when the data changes.

When synthetic data is used, the generator's hidden persona for each company
is available, so the clustering is also scored against it (Adjusted Rand Index
and Normalised Mutual Information). That check is impossible on real data and
is reported only for the synthetic run.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score, silhouette_score
from sklearn.preprocessing import StandardScaler

from . import config

SHARE_COLS = {p: f"share_{p.split()[0].lower()}" for p in config.PRODUCTS}
MODEL_FEATURES = ["log_txn_per_month", "log_avg_ticket", *SHARE_COLS.values(),
                  "active_month_ratio", "growth", "month_end_share", "volatility"]


def company_features(tx: pd.DataFrame, months: int = 12) -> pd.DataFrame:
    df = tx[["company_code", "company_name", "payment_mode", "amount", "transaction_date"]].copy()
    df["transaction_date"] = pd.to_datetime(df["transaction_date"])
    df["month"] = df["transaction_date"].dt.to_period("M")
    last = df["month"].max()
    df = df[df["month"] > last - months]
    n_months = df["month"].nunique()

    dim = df["transaction_date"].dt.days_in_month
    day = df["transaction_date"].dt.day
    df["salary"] = (day >= dim - 4) | (day <= 1)

    g = df.groupby("company_code")
    f = pd.DataFrame({
        "company_name": g["company_name"].first(),
        "txn_count": g.size(),
        "total_amount": g["amount"].sum(),
        "active_months": g["month"].nunique(),
        "month_end_share": g["salary"].mean(),
    })
    f["txn_per_month"] = f["txn_count"] / n_months
    f["avg_ticket"] = f["total_amount"] / f["txn_count"]
    f["active_month_ratio"] = f["active_months"] / n_months

    mix = pd.crosstab(df["company_code"], df["payment_mode"], normalize="index")
    for p, col in SHARE_COLS.items():
        f[col] = mix[p] if p in mix.columns else 0.0

    monthly = df.groupby(["company_code", "month"]).size().unstack(fill_value=0)
    monthly = monthly.reindex(columns=pd.period_range(last - n_months + 1, last, freq="M"), fill_value=0)
    x = np.arange(monthly.shape[1])
    logm = np.log1p(monthly.to_numpy(float))
    f["growth"] = pd.Series(np.polyfit(x, logm.T, 1)[0] if monthly.shape[1] >= 3 else 0.0,
                            index=monthly.index)
    mu = monthly.mean(axis=1).replace(0, np.nan)
    f["volatility"] = (monthly.std(axis=1) / mu).fillna(0)

    f["log_txn_per_month"] = np.log1p(f["txn_per_month"])
    f["log_avg_ticket"] = np.log(f["avg_ticket"].clip(lower=1))
    return f.fillna(0)


def _name_segment(c: pd.Series, volume_q: tuple[float, float]) -> str:
    tier = ("High-volume" if c["txn_per_month"] >= volume_q[1]
            else "Low-volume" if c["txn_per_month"] <= volume_q[0] else "Mid-volume")
    shares = {p: c[col] for p, col in SHARE_COLS.items()}
    top, top_share = max(shares.items(), key=lambda kv: kv[1])
    cheque = c[SHARE_COLS["BCHQ"]] + c[SHARE_COLS["CHEQUE OUTSOURCING"]]
    if cheque >= 0.55:
        product = "cheque & pay-order"
    elif top_share >= 0.5:
        product = {"IBFT": "IBFT", "COC": "cash-counter", "BCHQ": "pay-order",
                   "CHEQUE OUTSOURCING": "cheque-outsourcing"}[top]
    else:
        product = "mixed-product"
    tags = []
    if c["growth"] >= 0.04:
        tags.append("fast-growing")
    if c["month_end_share"] >= 0.35:
        tags.append("month-end payroll")
    if c["active_month_ratio"] < 0.8:
        tags.append("irregular")
    name = f"{tier} {product} users"
    return name + (f" ({', '.join(tags)})" if tags else "")


def run(tx: pd.DataFrame, ground_truth: pd.DataFrame | None = None, k_range=range(2, 9)) -> dict:
    feats = company_features(tx)
    X = StandardScaler().fit_transform(feats[MODEL_FEATURES])

    scores = {}
    models = {}
    for k in k_range:
        if k >= len(feats):
            break
        km = KMeans(n_clusters=k, n_init=20, random_state=config.RANDOM_STATE).fit(X)
        scores[k] = {"silhouette": float(silhouette_score(X, km.labels_)), "inertia": float(km.inertia_)}
        models[k] = km
    best_k = max(scores, key=lambda k: scores[k]["silhouette"])
    labels = models[best_k].labels_
    feats["cluster"] = labels

    vq = tuple(feats["txn_per_month"].quantile([0.33, 0.67]))
    prof = feats.groupby("cluster")[["txn_per_month", "avg_ticket", "total_amount", *SHARE_COLS.values(),
                                     "active_month_ratio", "growth", "month_end_share",
                                     "volatility"]].mean()
    names, seen = {}, {}
    for cl, row in prof.iterrows():
        nm = _name_segment(row, vq)
        seen[nm] = seen.get(nm, 0) + 1
        names[cl] = nm if seen[nm] == 1 else f"{nm} #{seen[nm]}"
    feats["segment"] = feats["cluster"].map(names)

    pca = PCA(n_components=2, random_state=config.RANDOM_STATE).fit(X)
    xy = pca.transform(X)
    feats["pc1"], feats["pc2"] = xy[:, 0], xy[:, 1]

    total_amt = feats["total_amount"].sum()
    segments = []
    for cl, row in prof.iterrows():
        members = feats[feats["cluster"] == cl]
        segments.append({
            "cluster": int(cl), "name": names[cl], "size": int(len(members)),
            "amount_share": float(members["total_amount"].sum() / total_amt),
            "txn_per_month": float(row["txn_per_month"]), "avg_ticket": float(row["avg_ticket"]),
            "growth_pct_per_month": float(np.expm1(row["growth"]) * 100),
            "month_end_share": float(row["month_end_share"]),
            "active_month_ratio": float(row["active_month_ratio"]),
            "mix": {p: float(row[c]) for p, c in SHARE_COLS.items()},
        })
    segments.sort(key=lambda s: -s["amount_share"])

    out = {
        "k": int(best_k),
        "k_scores": {str(k): v for k, v in scores.items()},
        "features": MODEL_FEATURES,
        "pca_explained_variance": [float(v) for v in pca.explained_variance_ratio_],
        "segments": segments,
        "companies": feats.reset_index()[["company_code", "company_name", "segment", "cluster",
                                          "txn_per_month", "avg_ticket", "total_amount", "growth",
                                          "pc1", "pc2"]].round(4).to_dict("records"),
    }
    if ground_truth is not None and "persona" in ground_truth:
        gt = ground_truth.set_index("company_code")["persona"].reindex(feats.index)
        ok = gt.notna()
        out["ground_truth_eval"] = {
            "adjusted_rand_index": float(adjusted_rand_score(gt[ok], labels[ok.to_numpy()])),
            "normalized_mutual_info": float(normalized_mutual_info_score(gt[ok], labels[ok.to_numpy()])),
            "n_personas": int(gt.nunique()),
            "crosstab": pd.crosstab(feats.loc[ok, "segment"], gt[ok]).to_dict(),
            # how the choice of k affects recovery of the hidden personas
            "ari_by_k": {str(k): float(adjusted_rand_score(gt[ok], m.labels_[ok.to_numpy()]))
                         for k, m in models.items()},
        }
    return out
