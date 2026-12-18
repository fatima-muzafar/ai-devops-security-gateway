"""
Phase 14 Stage 2 (decisions.md #127, #128, #130, #134): metrics and graphs on UNSEEN data (seed 44).

Run from backend/:  python -m ml.evaluation.phase14_report
Labels are read ONLY here, after scoring. The model never saw them (#130). This is a feature-level check,
NOT E2 (E2 = rules vs rules+ML through the real Gateway, Phase 17). Synthetic data: numbers are optimistic.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.database.enums import RiskLevel
from ml.data.dataset_builder import ANOMALY_FILE, DEFAULT_OUT, NORMAL_FILE
from ml.features.window_features import WINDOW_N
from ml.training.isolation_forest import (
    MODELS_DIR,
    LoadedModel,
    ModelFileError,
    anomaly_scores,
    load_model,
    matrix_for_model,
    read_rows,
    score_to_level,
    sha256_file,
)

ACCURACY_TARGET = 0.75
ML_RELEVANT_GROUPS = frozenset({"ml_only", "staged"})
ALL_GROUPS = frozenset({"rule_catchable", "ml_only", "staged"})


def _div(a: float, b: float) -> float:
    return a / b if b else 0.0


def compute_metrics(tp: int, fp: int, tn: int, fn: int) -> dict:
    precision = _div(tp, tp + fp)
    recall = _div(tp, tp + fn)
    return {
        "accuracy": _div(tp + tn, tp + fp + tn + fn),
        "precision": precision,
        "recall": recall,
        "f1": _div(2 * precision * recall, precision + recall),
        "fpr": _div(fp, fp + tn),
    }


def _is_full(row: dict) -> bool:
    return int(float(row["window_len"])) == WINDOW_N


def _score_rows(loaded: LoadedModel, rows: list[dict]) -> tuple[list[float | None], list[RiskLevel]]:
    """Scores (None = abstained, #128) and levels. Abstained rows count as LOW."""
    scores: list[float | None] = [None] * len(rows)
    idx = [i for i, r in enumerate(rows) if _is_full(r)]
    if idx:
        X = matrix_for_model([rows[i] for i in idx], loaded.columns, getattr(loaded, "log1p_columns", ()))
        values = anomaly_scores(loaded.model, X)
        for i, v in zip(idx, values):
            scores[i] = float(v)
    levels = [RiskLevel.LOW if s is None else score_to_level(s, loaded.thresholds) for s in scores]
    return scores, levels


def evaluate(loaded: LoadedModel, normal_rows: list[dict], anomaly_rows: list[dict]) -> dict:
    n_scores, n_levels = _score_rows(loaded, normal_rows)
    a_scores, a_levels = _score_rows(loaded, anomaly_rows)
    n_pred = [lvl is not RiskLevel.LOW for lvl in n_levels]
    a_pred = [lvl is not RiskLevel.LOW for lvl in a_levels]
    fp = sum(n_pred)
    tn = len(normal_rows) - fp
    normal_levels = {lvl.value: sum(1 for x in n_levels if x is lvl) for lvl in (RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH)}

    def view(groups: frozenset) -> dict:
        idx = [i for i, r in enumerate(anomaly_rows) if r["label_group"] in groups]
        tp = sum(a_pred[i] for i in idx)
        fn = len(idx) - tp
        return {
            "positive_groups": sorted(groups),
            "n_positives": len(idx),
            "n_negatives": len(normal_rows),
            "counts": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
            "metrics": compute_metrics(tp, fp, tn, fn),
        }

    views = {"ml_relevant": view(ML_RELEVANT_GROUPS), "all_rows": view(ALL_GROUPS)}

    episodes: dict[str, dict] = {}
    per_scenario: dict[str, dict] = {}
    for i, r in enumerate(anomaly_rows):
        sc = per_scenario.setdefault(r["scenario"], {
            "label_group": r["label_group"], "episodes": 0, "episodes_detected": 0, "episode_rate": 0.0,
            "rows": 0, "rows_flagged": 0, "rows_abstained": 0,
        })
        sc["rows"] += 1
        sc["rows_flagged"] += int(a_pred[i])
        sc["rows_abstained"] += int(a_scores[i] is None)
        ep = episodes.setdefault(r["sequence_id"], {"scenario": r["scenario"], "group": r["label_group"], "detected": False})
        ep["detected"] = ep["detected"] or a_pred[i]
    per_group: dict[str, dict] = {}
    for ep in episodes.values():
        sc = per_scenario[ep["scenario"]]
        sc["episodes"] += 1
        sc["episodes_detected"] += int(ep["detected"])
        g = per_group.setdefault(ep["group"], {"episodes": 0, "episodes_detected": 0, "episode_rate": 0.0})
        g["episodes"] += 1
        g["episodes_detected"] += int(ep["detected"])
    for d in list(per_scenario.values()) + list(per_group.values()):
        d["episode_rate"] = _div(d["episodes_detected"], d["episodes"])

    ml_idx = [i for i, r in enumerate(anomaly_rows) if r["label_group"] in ML_RELEVANT_GROUPS]
    return {
        "thresholds": {"medium": loaded.thresholds.medium, "high": loaded.thresholds.high},
        "n_normal_rows": len(normal_rows),
        "n_anomaly_rows": len(anomaly_rows),
        "abstained": {
            "normal": sum(1 for s in n_scores if s is None),
            "anomaly": sum(1 for s in a_scores if s is None),
        },
        "normal_levels": normal_levels,
        "fpr": {
            "medium_plus": _div(fp, len(normal_rows)),
            "high": _div(normal_levels["HIGH"], len(normal_rows)),
        },
        "views": views,
        "episode_detection": {"per_scenario": per_scenario, "per_label_group": per_group},
        "accuracy_target": ACCURACY_TARGET,
        "accuracy_target_met": views["ml_relevant"]["metrics"]["accuracy"] > ACCURACY_TARGET,
        "scores": {
            "normal": [s for s in n_scores if s is not None],
            "ml_relevant_anomalies": [a_scores[i] for i in ml_idx if a_scores[i] is not None],
        },
    }


def ensure_unseen(meta: dict, normal_csv: Path) -> None:
    """The evaluation normal file must not be the calibration file or the training file (#127)."""
    digest = sha256_file(normal_csv)
    if digest == meta.get("heldout_csv_sha256"):
        raise ValueError("The normal CSV is the calibration file (seed 43); use unseen data (seed 44).")
    if digest == meta.get("train_csv_sha256"):
        raise ValueError("The normal CSV is the training file; use unseen data (seed 44).")
    if digest in meta.get("extra_train_csv_sha256", []):
        raise ValueError("The normal CSV is an extra training file; use unseen data (seed 44).")


def format_report(result: dict) -> str:
    def m(view: str) -> str:
        v = result["views"][view]
        c, x = v["counts"], v["metrics"]
        return (
            f"  rows: {v['n_positives']} positives, {v['n_negatives']} negatives | "
            f"TP {c['tp']} FP {c['fp']} TN {c['tn']} FN {c['fn']}\n"
            f"  accuracy {x['accuracy']:.4f}  precision {x['precision']:.4f}  recall {x['recall']:.4f}  "
            f"f1 {x['f1']:.4f}  FPR {x['fpr']:.4f}"
        )

    lines = [
        "Phase 14 evaluation (seed-44 data; thresholds from seed-43 normal)",
        f"thresholds: MEDIUM {result['thresholds']['medium']:.6f}  HIGH {result['thresholds']['high']:.6f}",
        f"abstained (window_len < 5, counted as predicted normal): normal {result['abstained']['normal']}, "
        f"anomaly {result['abstained']['anomaly']}",
        f"normal rows at LOW/MEDIUM/HIGH: {result['normal_levels']['LOW']}/{result['normal_levels']['MEDIUM']}/"
        f"{result['normal_levels']['HIGH']}   FPR MEDIUM+ {result['fpr']['medium_plus']:.4f}  HIGH {result['fpr']['high']:.4f}",
        "ML-relevant view (normal + ml_only + staged):",
        m("ml_relevant"),
        f"  accuracy target (> {result['accuracy_target']:.0%}): " + ("MET" if result["accuracy_target_met"] else "NOT MET"),
        "All rows (adds rule_catchable, NOT ML evidence):",
        m("all_rows"),
        "Episode detection (an episode is caught if any row is flagged):",
    ]
    for name, d in sorted(result["episode_detection"]["per_scenario"].items()):
        lines.append(f"  {name:<20} [{d['label_group']}] {d['episodes_detected']}/{d['episodes']} = {d['episode_rate']:.3f}  "
                     f"(rows flagged {d['rows_flagged']}/{d['rows']}, abstained {d['rows_abstained']})")
    for name, d in sorted(result["episode_detection"]["per_label_group"].items()):
        lines.append(f"  group {name:<14} {d['episodes_detected']}/{d['episodes']} = {d['episode_rate']:.3f}")
    return "\n".join(lines)


def write_outputs(result: dict, out_dir: Path) -> dict:
    from ml.evaluation import plots  # lazy: matplotlib is needed only here

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = plots.write_figures(result, out_dir)
    to_json = {k: v for k, v in result.items() if k != "scores"}
    (out_dir / "metrics.json").write_text(json.dumps(to_json, indent=2) + "\n", encoding="utf-8")
    return paths


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 14 evaluation: metrics and four PNG graphs.")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_OUT / "seed44")
    p.add_argument("--models-dir", type=Path, default=MODELS_DIR)
    p.add_argument("--out", type=Path, default=None, help="default: <data-dir>/figures")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_dir = args.out or (args.data_dir / "figures")
    try:
        loaded = load_model(args.models_dir)
        normal_csv = args.data_dir / NORMAL_FILE
        anomaly_csv = args.data_dir / ANOMALY_FILE
        ensure_unseen(loaded.meta, normal_csv)
        result = evaluate(loaded, read_rows(normal_csv), read_rows(anomaly_csv))
    except (ModelFileError, FileNotFoundError, ValueError) as exc:
        print(f"Cannot run the evaluation: {exc}")
        return 1
    result["inputs"] = {
        "model_sha256": loaded.meta["model_sha256"],
        "normal_csv_sha256": sha256_file(normal_csv),
        "anomalies_csv_sha256": sha256_file(anomaly_csv),
    }
    paths = write_outputs(result, out_dir)
    print(format_report(result))
    print(f"Wrote {out_dir / 'metrics.json'}")
    for p in paths.values():
        print(f"Wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
