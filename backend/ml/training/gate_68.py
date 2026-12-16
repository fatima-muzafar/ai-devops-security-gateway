"""
Phase 14 Stage 1 (decisions.md #124, #132): the #68 gate.

Does the Isolation Forest SCORE move for version_jump_deploy rows when the two version columns are used?
Run from backend/:  python -m ml.training.gate_68
Reads train_features.csv, heldout_normal_features.csv and anomalies_features.csv (seed 43). Writes nothing.
The anomaly labels are used ONLY to pick the jump rows to look at; nothing is trained on them.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

from ml.data.dataset_builder import ANOMALY_FILE, DEFAULT_OUT, NORMAL_FILE
from ml.data.train_export import TRAIN_FILE
from ml.training.isolation_forest import (
    RANDOM_STATE,
    anomaly_scores,
    fit_model,
    full_window_rows,
    matrix_from_rows,
    read_rows,
    training_columns,
)

JUMP_SCENARIO = "version_jump_deploy"
GATE_PERCENTILE = 99.0
MIN_HIT_RATE = 0.80
MIN_LIFT = 0.30


def gate_verdict(hit_with: float, hit_without: float) -> bool:
    """PASS = with-version hit rate >= 0.80 AND at least 0.30 higher than without (#132)."""
    return hit_with >= MIN_HIT_RATE and round(hit_with - hit_without, 9) >= MIN_LIFT


def run_gate(train_rows: list[dict], heldout_rows: list[dict], anomaly_rows: list[dict],
             *, seed: int = RANDOM_STATE) -> dict:
    train_w5 = full_window_rows(train_rows)
    heldout_w5 = full_window_rows(heldout_rows)
    jump_all = [r for r in anomaly_rows if r["scenario"] == JUMP_SCENARIO]
    jump_w5 = full_window_rows(jump_all)
    if not jump_w5:
        raise ValueError("No scored version_jump_deploy rows in the anomalies file.")
    sizes = [int(float(r["version_change_delta"])) for r in jump_w5]
    result: dict = {
        "jump_rows_total": len(jump_all),
        "jump_rows_scored": len(jump_w5),
        "jump_rows_abstained": len(jump_all) - len(jump_w5),
        "percentile": GATE_PERCENTILE,
        "runs": {},
    }
    for name, include_version in (("with_version", True), ("without_version", False)):
        cols = training_columns(include_version)
        model = fit_model(matrix_from_rows(train_w5, cols), seed=seed)
        threshold = float(np.percentile(anomaly_scores(model, matrix_from_rows(heldout_w5, cols)), GATE_PERCENTILE))
        hits = anomaly_scores(model, matrix_from_rows(jump_w5, cols)) >= threshold
        per_size = {}
        for size in sorted(set(sizes)):
            idx = [i for i, s in enumerate(sizes) if s == size]
            per_size[size] = {"rows": len(idx), "hits": int(sum(hits[i] for i in idx))}
        result["runs"][name] = {
            "threshold": threshold,
            "hits": int(hits.sum()),
            "hit_rate": float(hits.sum()) / len(jump_w5),
            "per_jump_size": per_size,
        }
    result["pass"] = gate_verdict(
        result["runs"]["with_version"]["hit_rate"], result["runs"]["without_version"]["hit_rate"]
    )
    return result


def format_gate(result: dict) -> str:
    lines = [
        f"#68 gate: {JUMP_SCENARIO} rows: {result['jump_rows_total']} total, "
        f"{result['jump_rows_scored']} scored (window_len == 5), {result['jump_rows_abstained']} abstained",
        f"hit = score >= p{result['percentile']} of seed-43 held-out normal scores (per model)",
    ]
    for name, run in result["runs"].items():
        lines.append(f"  {name}: threshold {run['threshold']:.6f}, hits {run['hits']}/{result['jump_rows_scored']} "
                     f"= {run['hit_rate']:.3f}")
        for size, d in run["per_jump_size"].items():
            lines.append(f"      jump {size}: {d['hits']}/{d['rows']}")
    lines.append(f"rule: with >= {MIN_HIT_RATE:.2f} AND with - without >= {MIN_LIFT:.2f}")
    lines.append("VERDICT: " + ("PASS (keep the version columns)" if result["pass"]
                               else "FAIL (drop the version columns, #124)"))
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run the #68 gate (Phase 14).")
    p.add_argument("--train", type=Path, default=DEFAULT_OUT / TRAIN_FILE)
    p.add_argument("--heldout", type=Path, default=DEFAULT_OUT / NORMAL_FILE)
    p.add_argument("--anomalies", type=Path, default=DEFAULT_OUT / ANOMALY_FILE)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        result = run_gate(read_rows(args.train), read_rows(args.heldout), read_rows(args.anomalies))
    except FileNotFoundError as exc:
        print(f"Missing file: {exc.filename}. Run the Phase 13 dataset_builder and train_export first.")
        return 1
    print(format_gate(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
