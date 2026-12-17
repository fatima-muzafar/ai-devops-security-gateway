"""
Phase 14 accuracy improvement study (decisions.md #135, #136, #138).

Run from backend/:  python -m ml.evaluation.improvement_study
Trains variants V0..V4 IN MEMORY on normal rows only, calibrates each on seed-43 normal (p98 / p99.5), and scores
them with the SAME evaluation code as the Stage 2 report on the VALIDATION set (seed 45). It never writes to
ml/models and never touches the seed-44 test files. Labels are used only inside report.evaluate(), after scoring.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from ml.data.dataset_builder import ANOMALY_FILE, DEFAULT_OUT, NORMAL_FILE
from ml.data.train_export import TRAIN_FILE
from ml.evaluation.phase14_report import evaluate
from ml.training.isolation_forest import (
    LOG1P_COLUMNS,
    LoadedModel,
    anomaly_scores,
    calibrate_thresholds,
    fit_model,
    full_window_rows,
    matrix_for_model,
    read_rows,
    sha256_file,
    training_columns,
)

FPR_CEILING = 0.03
ACCURACY_TARGET = 0.75
DEFAULT_EXTRA_SEEDS = (46, 47, 48)


@dataclass(frozen=True)
class Variant:
    name: str
    description: str
    log1p: tuple
    n_estimators: int
    max_samples_all: bool
    use_extra: bool


# Order = number of changes, fewest first: a tie in accuracy keeps the earlier variant (#135).
VARIANTS = (
    Variant("V0", "current: 17 features, 200 trees, default max_samples", (), 200, False, False),
    Variant("V1", "A: log1p on 5 columns", LOG1P_COLUMNS, 200, False, False),
    Variant("V2", "B: max_samples = all rows, 300 trees", (), 300, True, False),
    Variant("V3", "A+B", LOG1P_COLUMNS, 300, True, False),
    Variant("V4", "A+B+D: + normal rows of seeds 46-48", LOG1P_COLUMNS, 300, True, True),
)


def run_variant(variant: Variant, train_rows: list[dict], extra_rows: list[dict],
                calibration_rows: list[dict], normal_rows: list[dict], anomaly_rows: list[dict]) -> dict:
    rows = full_window_rows(train_rows)
    if variant.use_extra:
        rows = rows + full_window_rows(extra_rows)
    cols = training_columns(False)
    X = matrix_for_model(rows, cols, variant.log1p)
    model = fit_model(
        X,
        n_estimators=variant.n_estimators,
        max_samples=len(rows) if variant.max_samples_all else "auto",
    )
    cal_scores = anomaly_scores(model, matrix_for_model(full_window_rows(calibration_rows), cols, variant.log1p))
    thresholds = calibrate_thresholds(cal_scores)
    loaded = LoadedModel(model=model, meta={}, columns=cols, thresholds=thresholds, log1p_columns=tuple(variant.log1p))
    result = evaluate(loaded, normal_rows, anomaly_rows)
    ml = result["views"]["ml_relevant"]
    per_scenario = result["episode_detection"]["per_scenario"]
    return {
        "name": variant.name,
        "description": variant.description,
        "settings": {
            "log1p_columns": list(variant.log1p),
            "n_estimators": variant.n_estimators,
            "max_samples": len(rows) if variant.max_samples_all else "auto",
            "extra_training_rows": len(full_window_rows(extra_rows)) if variant.use_extra else 0,
        },
        "train_rows": len(rows),
        "thresholds": result["thresholds"],
        "accuracy": ml["metrics"]["accuracy"],
        "precision": ml["metrics"]["precision"],
        "recall": ml["metrics"]["recall"],
        "f1": ml["metrics"]["f1"],
        "fpr_medium_plus": result["fpr"]["medium_plus"],
        "fpr_high": result["fpr"]["high"],
        "counts": ml["counts"],
        "episode_rate": {k: v["episode_rate"] for k, v in per_scenario.items()},
        "row_flag_rate": {k: (v["rows_flagged"] / v["rows"] if v["rows"] else 0.0) for k, v in per_scenario.items()},
    }


def select_variant(results: list[dict]) -> str | None:
    """Pre-registered rule (#135): FPR(MEDIUM+) <= ceiling, then highest accuracy; a tie keeps the earlier one."""
    candidates = [r for r in results if r["fpr_medium_plus"] <= FPR_CEILING]
    if not candidates:
        return None
    best = candidates[0]
    for r in candidates[1:]:
        if r["accuracy"] > best["accuracy"]:
            best = r
    return best["name"]


def ensure_distinct(paths: list[Path]) -> None:
    seen: dict[str, Path] = {}
    for p in paths:
        digest = sha256_file(p)
        if digest in seen:
            raise ValueError(f"{p} has the same content as {seen[digest]}; every data file must be different (#138).")
        seen[digest] = p


def run_study(train_rows, extra_rows, calibration_rows, normal_rows, anomaly_rows) -> dict:
    results = [run_variant(v, train_rows, extra_rows, calibration_rows, normal_rows, anomaly_rows) for v in VARIANTS]
    selected = select_variant(results)
    chosen = next((r for r in results if r["name"] == selected), None)
    return {
        "variants": results,
        "selection": {
            "rule": f"FPR(MEDIUM+) <= {FPR_CEILING}, then highest ML-relevant accuracy; tie -> fewer changes",
            "selected": selected,
            "selected_accuracy": chosen["accuracy"] if chosen else None,
            "accuracy_target": ACCURACY_TARGET,
            "target_met_on_validation": bool(chosen and chosen["accuracy"] > ACCURACY_TARGET),
        },
    }


def format_study(study: dict) -> str:
    lines = [
        "Accuracy improvement study (validation seed 45; thresholds from seed-43 normal; ML-relevant view)",
        f"{'variant':<8}{'accuracy':>10}{'precision':>11}{'recall':>9}{'f1':>8}{'FPR':>8}{'train':>8}   thresholds (MEDIUM / HIGH)",
    ]
    for r in study["variants"]:
        lines.append(
            f"{r['name']:<8}{r['accuracy']:>10.4f}{r['precision']:>11.4f}{r['recall']:>9.4f}{r['f1']:>8.4f}"
            f"{r['fpr_medium_plus']:>8.4f}{r['train_rows']:>8}   {r['thresholds']['medium']:.6f} / {r['thresholds']['high']:.6f}"
        )
    names = [r["name"] for r in study["variants"]]
    lines.append("")
    lines.append("Episode detection rate per scenario (an episode is caught if any row is flagged):")
    lines.append(f"{'scenario':<22}" + "".join(f"{n:>8}" for n in names))
    for scen in sorted(study["variants"][0]["episode_rate"]):
        lines.append(f"{scen:<22}" + "".join(f"{r['episode_rate'][scen]:>8.3f}" for r in study["variants"]))
    lines.append("")
    lines.append("Row flag rate per scenario (rows flagged / rows):")
    lines.append(f"{'scenario':<22}" + "".join(f"{n:>8}" for n in names))
    for scen in sorted(study["variants"][0]["row_flag_rate"]):
        lines.append(f"{scen:<22}" + "".join(f"{r['row_flag_rate'][scen]:>8.3f}" for r in study["variants"]))
    sel = study["selection"]
    lines.append("")
    if sel["selected"] is None:
        lines.append(f"SELECTED: none (no variant has FPR(MEDIUM+) <= {FPR_CEILING})")
    else:
        lines.append(
            f"SELECTED by the pre-registered rule: {sel['selected']} (accuracy {sel['selected_accuracy']:.4f}); "
            f"target > {sel['accuracy_target']:.0%} on seed 45: " + ("MET" if sel["target_met_on_validation"] else "NOT MET")
        )
    lines.append("This is validation data (seed 45). The seed-44 result comes only after approval (#135).")
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 14 accuracy improvement study (seed-45 validation).")
    p.add_argument("--train", type=Path, default=DEFAULT_OUT / TRAIN_FILE)
    p.add_argument("--calibration", type=Path, default=DEFAULT_OUT / NORMAL_FILE)
    p.add_argument("--validation-dir", type=Path, default=DEFAULT_OUT / "seed45")
    p.add_argument("--extra-dirs", type=Path, nargs="*",
                   default=[DEFAULT_OUT / f"seed{n}" for n in DEFAULT_EXTRA_SEEDS])
    p.add_argument("--out", type=Path, default=None, help="default: <validation-dir>/study")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_dir = args.out or (args.validation_dir / "study")
    val_normal = args.validation_dir / NORMAL_FILE
    val_anomalies = args.validation_dir / ANOMALY_FILE
    extra_files = [d / NORMAL_FILE for d in args.extra_dirs]
    try:
        ensure_distinct([args.train, args.calibration, val_normal, *extra_files])
        extra_rows: list[dict] = []
        for f in extra_files:
            extra_rows += read_rows(f)
        study = run_study(
            read_rows(args.train), extra_rows, read_rows(args.calibration),
            read_rows(val_normal), read_rows(val_anomalies),
        )
    except FileNotFoundError as exc:
        print(f"Missing file: {exc.filename}. Build seeds 45-48 with ml.data.dataset_builder first (#136).")
        return 1
    except ValueError as exc:
        print(f"Cannot run the study: {exc}")
        return 1
    study["inputs"] = {
        "train_csv_sha256": sha256_file(args.train),
        "calibration_csv_sha256": sha256_file(args.calibration),
        "validation_normal_csv_sha256": sha256_file(val_normal),
        "validation_anomalies_csv_sha256": sha256_file(val_anomalies),
        "extra_csv_sha256": [sha256_file(f) for f in extra_files],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "variants.json").write_text(json.dumps(study, indent=2) + "\n", encoding="utf-8")
    print(format_study(study))
    print(f"Wrote {out_dir / 'variants.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
