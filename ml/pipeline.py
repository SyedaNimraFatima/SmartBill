"""End-to-end ML pipeline: data -> models -> evaluation -> dashboard artefacts.

    python -m ml.pipeline                 # auto: real history if >= 13 months, else synthetic
    python -m ml.pipeline --source synthetic
    python -m ml.pipeline --source history

Outputs
  ml_store/artifacts/{forecast,segments,anomalies,meta}.json   read by the Django page
  ml_store/reports/model_report.md + *.png                    evaluation write-up
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import anomaly, config, forecasting, history, segmentation

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#6250d6"]
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e6e5e0"


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if isinstance(o, pd.Period):
        return str(o)
    raise TypeError(type(o))


def _clean(o):
    """Recursively replace NaN/inf with None so the JSON is valid for browsers."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, float) and not np.isfinite(o):
        return None
    return o


def _write(name: str, obj) -> None:
    path = config.ARTIFACT_DIR / f"{name}.json"
    plain = json.loads(json.dumps(obj, default=_json_default))
    path.write_text(json.dumps(_clean(plain), allow_nan=False))


def run(source: str = "auto") -> dict:
    config.ensure_dirs()
    t0 = time.time()
    tx, used = history.load_source(source)
    tx = tx.copy()
    tx["transaction_date"] = pd.to_datetime(tx["transaction_date"])
    tx["amount"] = pd.to_numeric(tx["amount"], errors="coerce")
    truth_cols = [c for c in ("is_anomaly", "anomaly_type") if c in tx.columns]
    clean = tx[~tx["is_anomaly"]] if "is_anomaly" in tx else tx
    print(f"[ml] {len(tx):,} transactions from '{used}' "
          f"({tx['transaction_date'].min():%Y-%m} to {tx['transaction_date'].max():%Y-%m})")

    timings = {}
    s = time.time()
    fc = forecasting.run(tx.drop(columns=truth_cols))
    timings["forecasting"] = time.time() - s
    print(f"[ml] forecasting done ({timings['forecasting']:.0f}s) -> {fc['horizon_month']}")

    s = time.time()
    gt = None
    gt_path = config.SYNTHETIC_DIR / "companies_ground_truth.csv"
    if used == "synthetic" and gt_path.exists():
        gt = pd.read_csv(gt_path)
    seg = segmentation.run(clean, gt)
    timings["segmentation"] = time.time() - s
    print(f"[ml] segmentation done ({timings['segmentation']:.0f}s) -> k={seg['k']}")

    s = time.time()
    an = anomaly.run(tx)
    timings["anomaly"] = time.time() - s
    print(f"[ml] anomaly detection done ({timings['anomaly']:.0f}s) -> {an['n_alerts']} alerts")

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": used,
        "n_transactions": int(len(tx)),
        "n_companies": int(tx["company_code"].nunique()),
        "date_range": [f"{tx['transaction_date'].min():%Y-%m-%d}", f"{tx['transaction_date'].max():%Y-%m-%d}"],
        "n_months": int(tx["transaction_date"].dt.to_period("M").nunique()),
        "timings_sec": {k: round(v, 1) for k, v in timings.items()},
        "total_sec": round(time.time() - t0, 1),
    }
    # the detailed backtest rows are for the report, not the dashboard
    fc_dash = json.loads(json.dumps(fc, default=_json_default))
    for tgt in fc_dash["targets"].values():
        for p in tgt.values():
            p.pop("backtest_detail", None)
    _write("forecast", fc_dash)
    _write("segments", seg)
    _write("anomalies", an)
    _write("meta", meta)
    write_report(fc, seg, an, meta)
    print(f"[ml] artefacts -> {config.ARTIFACT_DIR}\n[ml] report    -> {config.REPORT_DIR / 'model_report.md'}")
    return meta


# ------------------------------------------------------------------ report
def _style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def write_report(fc: dict, seg: dict, an: dict, meta: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "axes.titleweight": "bold", "axes.titlesize": 11,
                         "text.color": INK, "axes.labelcolor": INK2})
    R = config.REPORT_DIR

    # 1) forecast chart per product (count)
    cnt = fc["targets"]["count"]
    fig, axes = plt.subplots(2, 2, figsize=(12, 6.5), sharex=False)
    for ax, (prod, d) in zip(axes.flat, cnt.items()):
        hd = pd.to_datetime(d["history"]["dates"])
        fd = pd.to_datetime(d["forecast"]["dates"])
        ax.plot(hd, d["history"]["values"], color=SERIES[0], linewidth=1.4, label="Actual")
        ax.fill_between(fd, d["forecast"]["lo"], d["forecast"]["hi"], color=SERIES[1], alpha=0.18,
                        linewidth=0, label="10-90% band")
        ax.plot(fd, d["forecast"]["values"], color=SERIES[1], linewidth=1.6, label="Forecast")
        ax.set_title(f"{prod} - {d['model_label']}", loc="left")
        _style(ax)
        ax.tick_params(axis="x", rotation=0)
        ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b"))
    axes.flat[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle(f"Daily transactions: last {len(hd)} days and forecast for {fc['horizon_month']}",
                 x=0.01, ha="left", fontweight="bold")
    fig.tight_layout()
    fig.savefig(R / "forecast.png", dpi=130)
    plt.close(fig)

    # 2) backtest comparison (monthly MAPE by model, count target)
    prods = list(cnt)
    models = forecasting.MODELS
    fig, ax = plt.subplots(figsize=(9, 3.6))
    w = 0.8 / len(models)
    for i, m in enumerate(models):
        vals = [cnt[p]["backtest"][m]["month_mape"] * 100 for p in prods]
        ax.bar(np.arange(len(prods)) + (i - (len(models) - 1) / 2) * w, vals, w - 0.03, color=SERIES[i],
               label=forecasting.MODEL_LABELS[m])
    ax.set_xticks(np.arange(len(prods)), prods)
    ax.set_ylabel("Monthly-total error, MAPE %")
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}%"))
    ax.set_title(f"Backtest: forecast error per model ({len(fc['backtest_months'])} rolling origins, log scale)",
                 loc="left")
    ax.legend(frameon=False, fontsize=8, ncol=2, loc="upper left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(R / "forecast_backtest.png", dpi=130)
    plt.close(fig)

    # 3) segments PCA scatter
    comp = pd.DataFrame(seg["companies"])
    fig, ax = plt.subplots(figsize=(9, 5))
    markers = ["o", "s", "^", "D", "v", "P", "X", "*"]
    for i, (name, g) in enumerate(comp.groupby("segment")):
        ax.scatter(g["pc1"], g["pc2"], s=34, color=SERIES[i % len(SERIES)], marker=markers[i % 8],
                   edgecolor="white", linewidth=0.8, label=f"{name} ({len(g)})")
    ev = seg["pca_explained_variance"]
    ax.set_xlabel(f"PC1 ({ev[0]:.0%} of variance)")
    ax.set_ylabel(f"PC2 ({ev[1]:.0%} of variance)")
    ax.set_title(f"Customer segments (K-Means, k={seg['k']}) projected on 2 principal components", loc="left")
    ax.legend(frameon=False, fontsize=8, loc="best")
    _style(ax)
    fig.tight_layout()
    fig.savefig(R / "segments.png", dpi=130)
    plt.close(fig)

    # 4) k selection
    ks = sorted(int(k) for k in seg["k_scores"])
    fig, ax = plt.subplots(figsize=(6, 3.2))
    ax.plot(ks, [seg["k_scores"][str(k)]["silhouette"] for k in ks], color=SERIES[0], marker="o",
            linewidth=1.6, label="Silhouette")
    if "ground_truth_eval" in seg:
        ax.plot(ks, [seg["ground_truth_eval"]["ari_by_k"][str(k)] for k in ks], color=SERIES[1],
                marker="s", linewidth=1.6, label="ARI vs hidden personas")
    ax.axvline(seg["k"], color=INK2, linewidth=0.8, linestyle="--")
    ax.set_xlabel("k (number of clusters)")
    ax.set_title("Choosing k", loc="left")
    ax.legend(frameon=False, fontsize=8)
    _style(ax)
    fig.tight_layout()
    fig.savefig(R / "segments_k.png", dpi=130)
    plt.close(fig)

    # ---------------------------------------------------------- markdown
    L = []
    L.append("# SmartBill - ML model report\n")
    L.append(f"_Generated {meta['generated_at']} from **{meta['source']}** data: "
             f"{meta['n_transactions']:,} transactions, {meta['n_companies']} companies, "
             f"{meta['n_months']} months ({meta['date_range'][0]} to {meta['date_range'][1]}). "
             f"Pipeline runtime {meta['total_sec']:.0f}s._\n")
    if meta["source"] == "synthetic":
        L.append("> These numbers come from the synthetic generator (`ml/synthetic.py`). They show the "
                 "pipeline works and that each model recovers structure that is known to be in the data; "
                 "they are **not** claims about performance on the real bank data.\n")

    L.append("## 1. Transaction volume forecasting\n")
    L.append(f"Forecast month: **{fc['horizon_month']}**. Rolling-origin backtest over "
             f"{', '.join(fc['backtest_months'])}: train on all data before each month, forecast the whole month.\n")
    L.append("![forecast](forecast.png)\n")
    L.append("![backtest](forecast_backtest.png)\n")
    for tgt, label in forecasting.TARGETS.items():
        L.append(f"**Monthly-total MAPE - {label}** (lower is better; selected model in bold)\n")
        L.append("| Product | " + " | ".join(forecasting.MODEL_LABELS[m] for m in forecasting.MODELS) + " | Forecast | 80% interval |")
        L.append("|---|" + "---:|" * (len(forecasting.MODELS) + 2))
        for prod, d in fc["targets"][tgt].items():
            cells = []
            for m in forecasting.MODELS:
                v = f"{d['backtest'][m]['month_mape']:.1%}"
                cells.append(f"**{v}**" if m == d["model"] else v)
            lo, hi = d["interval_80"]
            L.append(f"| {prod} | " + " | ".join(cells) + f" | {d['forecast_total']:,.0f} | {lo:,.0f} - {hi:,.0f} |")
        L.append("")
    daily_err = np.mean([cnt[p]["backtest"]["ets"]["month_mape"] for p in prods])
    monthly_err = np.mean([cnt[p]["backtest"]["ets_monthly"]["month_mape"] for p in prods])
    L.append(f"**Holt-Winters on daily values vs monthly totals.** Averaged over products, the daily fit's "
             f"monthly-total error was {daily_err:.1%} and the monthly-totals fit's was {monthly_err:.1%}. "
             "Every daily training window ends on the month-end salary peak, and a local-level model carries "
             "that last level forward, so the daily fit tends to forecast a whole month at peak volume; "
             "monthly totals contain the spike instead of ending on it. Each product uses the model with the "
             "lowest backtest error (bold in the tables above).\n")

    L.append("## 2. Customer segmentation\n")
    L.append(f"Features ({len(seg['features'])}): " + ", ".join(f"`{f}`" for f in seg["features"]) +
             ". Standardised, K-Means with k=2..8, k chosen by silhouette score "
             f"(**k={seg['k']}**, silhouette {seg['k_scores'][str(seg['k'])]['silhouette']:.2f}).\n")
    L.append("![segments](segments.png)\n")
    L.append("| Segment | Companies | Share of amount | Txn / month | Avg ticket (PKR) | Growth / month |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for sgm in seg["segments"]:
        L.append(f"| {sgm['name']} | {sgm['size']} | {sgm['amount_share']:.1%} | {sgm['txn_per_month']:,.0f} | "
                 f"{sgm['avg_ticket']:,.0f} | {sgm['growth_pct_per_month']:+.1f}% |")
    L.append("")
    if "ground_truth_eval" in seg:
        g = seg["ground_truth_eval"]
        best_ari_k = max(g["ari_by_k"], key=g["ari_by_k"].get)
        L.append(f"**Check against the generator's hidden personas** ({g['n_personas']} personas): "
                 f"ARI {g['adjusted_rand_index']:.2f}, NMI {g['normalized_mutual_info']:.2f} at the chosen k. "
                 f"The best ARI over all k is {g['ari_by_k'][best_ari_k]:.2f} at k={best_ari_k}.\n")
        L.append("![k](segments_k.png)\n")
        ct = pd.DataFrame(g["crosstab"]).fillna(0).astype(int)
        L.append("| Segment \\ hidden persona | " + " | ".join(ct.columns) + " |")
        L.append("|---|" + "---:|" * len(ct.columns))
        for idx, row in ct.iterrows():
            L.append(f"| {idx} | " + " | ".join(str(v) for v in row) + " |")
        L.append("")

    L.append("## 3. Anomaly detection\n")
    L.append("Isolation Forest on four company-relative features (amount vs the company's own history, "
             "product rarity, excess daily volume, near-duplicate amounts), trained on the previous month "
             "and applied to the new month. Alert budget: top "
             f"{an['contamination']:.1%} of transactions.\n")
    if "evaluation" in an:
        e = an["evaluation"]
        L.append(f"Evaluated on {e['n_transactions']:,} transactions over {len(e['months'])} months with "
                 f"{e['n_true_anomalies']:,} injected anomalies.\n")
        L.append("| Method | ROC-AUC | Average precision | Precision | Recall |")
        L.append("|---|---:|---:|---:|---:|")
        for k, lab in (("zscore_rule", "Baseline: robust z-score > 3.5"), ("isolation_forest", "Isolation Forest")):
            m = e[k]
            L.append(f"| {lab} | {m['roc_auc']:.3f} | {m['average_precision']:.3f} | {m['precision']:.1%} | {m['recall']:.1%} |")
        L.append("\n**Recall by anomaly type**\n")
        L.append("| Type | n | z-score rule | Isolation Forest |")
        L.append("|---|---:|---:|---:|")
        for t, v in e["recall_by_type"].items():
            L.append(f"| {t} | {v['n']} | {v['zscore_rule']:.0%} | {v['isolation_forest']:.0%} |")
        L.append("\n" + _anomaly_summary(e) + "\n")
    L.append(f"Latest month ({an['month']}): {an['n_scored']:,} transactions scored, "
             f"{an['n_flagged']} flagged, grouped into {an['n_alerts']} alerts.\n")
    L.append("## Limitations\n")
    L.append("- Synthetic results validate the method, not real-world accuracy; rerun on real history "
             "(`manage.py ml_import_history`) and report aggregate metrics only.\n"
             "- Eid dates are approximate (moon sighting) and must be extended each year in `ml/config.py`.\n"
             f"- Forecast intervals are empirical from {len(fc['backtest_months'])} backtest months, so they are coarse.\n"
             "- Segments are re-fitted on each run; names are generated from centroids, so the same "
             "company can move segment as its behaviour changes - by design.\n")
    (R / "model_report.md").write_text("\n".join(L))


def _anomaly_summary(e: dict) -> str:
    """One paragraph comparing the two detectors, written from this run's numbers."""
    def join(items):
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]

    better_if, better_rule = [], []
    for t, v in e["recall_by_type"].items():
        name, i_f, rule = t.replace("_", " "), v["isolation_forest"], v["zscore_rule"]
        if i_f > rule + 0.05:
            better_if.append(f"{name} ({i_f:.0%} vs {rule:.0%})")
        elif rule > i_f + 0.05:
            better_rule.append(f"{name} ({rule:.0%} vs {i_f:.0%})")
    parts = ["The z-score rule only looks at amounts."]
    if better_if:
        parts.append(f"Isolation Forest has higher recall on {join(better_if)}.")
    if better_rule:
        parts.append(f"The z-score rule has higher recall on {join(better_rule)}.")
    prec = e["isolation_forest"]["precision"]
    parts.append(f"Isolation Forest precision is {prec:.0%}; flags on transactions that are extreme but were "
                 "not injected count against it, although they are what an analyst would want to review.")
    return " ".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train SmartBill ML models and write dashboard artefacts")
    ap.add_argument("--source", choices=["auto", "synthetic", "history"], default="auto")
    a = ap.parse_args(argv)
    run(a.source)


if __name__ == "__main__":
    main()
