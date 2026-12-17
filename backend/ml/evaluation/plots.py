"""
Phase 14 Stage 2 (decisions.md #130, #131, #134): the four evaluation graphs as PNG files.

Only this module imports matplotlib (Agg backend: files only, no window). The Gateway never imports it.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

DPI = 200
NOTE = "Synthetic data (Section 23): numbers are optimistic."
ACCURACY_TARGET = 0.75
GROUP_ORDER = ("rule_catchable", "ml_only", "staged")
GROUP_COLORS = {"rule_catchable": "#9e9e9e", "ml_only": "#1f77b4", "staged": "#ff7f0e"}
FILES = {
    "confusion_matrix": "confusion_matrix.png",
    "metrics_comparison": "metrics_comparison.png",
    "score_distribution": "score_distribution.png",
    "scenario_detection": "scenario_detection.png",
}
METRIC_KEYS = ("accuracy", "precision", "recall", "f1", "fpr")
METRIC_LABELS = ("Accuracy", "Precision", "Recall", "F1", "FPR")


def _save(fig, path: Path) -> None:
    fig.text(0.5, 0.01, NOTE, ha="center", fontsize=7)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_confusion_matrix(counts: dict, path: Path) -> None:
    cm = np.array([[counts["tn"], counts["fp"]], [counts["fn"], counts["tp"]]])
    fig, ax = plt.subplots(figsize=(5.5, 4.8))
    ax.imshow(cm, cmap="Blues")
    ax.set_xticks([0, 1])
    ax.set_xticklabels(["Predicted normal", "Predicted anomaly"])
    ax.set_yticks([0, 1])
    ax.set_yticklabels(["Actual normal", "Actual anomaly"])
    top = max(int(cm.max()), 1)
    for i in range(2):
        for j in range(2):
            value = int(cm[i, j])
            ax.text(j, i, str(value), ha="center", va="center", fontsize=16,
                    color="white" if value > top / 2 else "black")
    ax.set_title("Confusion matrix (ML-relevant view, seed 44)")
    _save(fig, path)


def plot_metrics_comparison(ml_metrics: dict, all_metrics: dict, path: Path) -> None:
    x = np.arange(len(METRIC_KEYS))
    width = 0.38
    fig, ax = plt.subplots(figsize=(8, 4.8))
    for offset, metrics, label, color in (
        (-width / 2, ml_metrics, "ML-relevant view", "#1f77b4"),
        (width / 2, all_metrics, "All rows (incl. rule-catchable)", "#9e9e9e"),
    ):
        values = [metrics[k] for k in METRIC_KEYS]
        bars = ax.bar(x + offset, values, width, label=label, color=color)
        for bar, value in zip(bars, values):
            ax.text(bar.get_x() + bar.get_width() / 2, value + 0.015, f"{value:.2f}",
                    ha="center", va="bottom", fontsize=8)
    ax.axhline(ACCURACY_TARGET, linestyle="--", color="#d62728", linewidth=1, label="Accuracy target 0.75")
    ax.set_xticks(x)
    ax.set_xticklabels(METRIC_LABELS)
    ax.set_ylim(0, 1.15)
    ax.set_ylabel("Value")
    ax.set_title("Performance metrics comparison (seed 44)")
    ax.legend(fontsize=8, loc="upper right")
    _save(fig, path)


def plot_score_distribution(normal_scores, anomaly_scores, thresholds: dict, path: Path) -> None:
    normal = np.asarray(normal_scores, dtype=float)
    anomaly = np.asarray(anomaly_scores, dtype=float)
    pooled = np.concatenate([normal, anomaly, np.array([thresholds["medium"], thresholds["high"]])])
    bins = np.linspace(float(pooled.min()), float(pooled.max()) + 1e-9, 41)
    fig, ax = plt.subplots(figsize=(8, 4.8))
    if normal.size:
        ax.hist(normal, bins=bins, alpha=0.6, color="#1f77b4", label=f"Normal (n={normal.size})")
    if anomaly.size:
        ax.hist(anomaly, bins=bins, alpha=0.6, color="#ff7f0e", label=f"Anomaly, ML-relevant (n={anomaly.size})")
    ax.axvline(thresholds["medium"], linestyle="--", color="#e6a700", label=f"MEDIUM threshold {thresholds['medium']:.3f}")
    ax.axvline(thresholds["high"], linestyle="--", color="#d62728", label=f"HIGH threshold {thresholds['high']:.3f}")
    ax.set_xlabel("Anomaly score (higher = more strange)")
    ax.set_ylabel("Rows")
    ax.set_title("Anomaly score distribution with thresholds (scored rows, seed 44)")
    ax.legend(fontsize=8)
    _save(fig, path)


def plot_scenario_detection(per_scenario: dict, path: Path) -> None:
    names = sorted(per_scenario, key=lambda n: (GROUP_ORDER.index(per_scenario[n]["label_group"]), n))
    rates = [per_scenario[n]["episode_rate"] * 100 for n in names]
    colors = [GROUP_COLORS[per_scenario[n]["label_group"]] for n in names]
    labels = [n + (" (not ML evidence)" if per_scenario[n]["label_group"] == "rule_catchable" else "") for n in names]
    fig, ax = plt.subplots(figsize=(9, 5.2))
    y = np.arange(len(names))
    ax.barh(y, rates, color=colors)
    for yi, n, rate in zip(y, names, rates):
        d = per_scenario[n]
        ax.text(rate + 1, yi, f"{d['episodes_detected']}/{d['episodes']} ({rate:.0f}%)", va="center", fontsize=8)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, 125)
    ax.set_xlabel("Episodes detected (%): at least one row flagged MEDIUM or HIGH")
    ax.set_title("Scenario-wise detection rate (seed 44)")
    ax.legend(handles=[Patch(color=GROUP_COLORS[g], label=g) for g in GROUP_ORDER], fontsize=8, loc="lower right")
    _save(fig, path)


def write_figures(result: dict, out_dir: Path) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {key: out_dir / name for key, name in FILES.items()}
    plot_confusion_matrix(result["views"]["ml_relevant"]["counts"], paths["confusion_matrix"])
    plot_metrics_comparison(
        result["views"]["ml_relevant"]["metrics"], result["views"]["all_rows"]["metrics"], paths["metrics_comparison"]
    )
    plot_score_distribution(
        result["scores"]["normal"], result["scores"]["ml_relevant_anomalies"], result["thresholds"],
        paths["score_distribution"],
    )
    plot_scenario_detection(result["episode_detection"]["per_scenario"], paths["scenario_detection"])
    return paths
