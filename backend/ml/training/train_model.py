"""
Phase 14 Stage 1 (decisions.md #125-#127, #132): train the Isolation Forest and calibrate the thresholds.

Run from backend/:
  python -m ml.training.train_model --version-columns yes|no [--preset baseline|v4]
Reads train_features.csv (seed 42, normal, from the DB export) and heldout_normal_features.csv (seed 43).
Uses window_len == 5 rows only. The model sees NO label column and NO anomaly file.
Writes backend/ml/models/isolation_forest.joblib and model_meta.json (git-ignored).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ml.data.dataset_builder import DEFAULT_OUT, NORMAL_FILE
from ml.data.train_export import TRAIN_FILE
from ml.training.isolation_forest import (
    LOG1P_COLUMNS,
    MODEL_FILE,
    MODELS_DIR,
    N_ESTIMATORS,
    anomaly_scores,
    build_meta,
    calibrate_thresholds,
    fit_model,
    full_window_rows,
    matrix_for_model,
    read_rows,
    save_model,
    sha256_file,
    training_columns,
)

# Decisions #136, #139, #140. "v4" = the variant selected on the seed-45 validation set.
PRESETS = {
    "baseline": {"log1p_columns": (), "n_estimators": N_ESTIMATORS, "max_samples_all": False},
    "v4": {"log1p_columns": LOG1P_COLUMNS, "n_estimators": 300, "max_samples_all": True},
}
V4_EXTRA_SEEDS = (46, 47, 48)


def default_extra_files(preset: str) -> list[Path]:
    if preset != "v4":
        return []
    return [DEFAULT_OUT / f"seed{n}" / NORMAL_FILE for n in V4_EXTRA_SEEDS]


def ensure_distinct(paths: list[Path]) -> None:
    seen: dict[str, Path] = {}
    for p in paths:
        digest = sha256_file(p)
        if digest in seen:
            raise ValueError(f"{p} has the same content as {seen[digest]}; every data file must be different (#140).")
        seen[digest] = p


def train_and_save(
    train_csv: Path,
    heldout_csv: Path,
    out_dir: Path,
    *,
    include_version: bool,
    log1p_columns=(),
    n_estimators: int = N_ESTIMATORS,
    max_samples_all: bool = False,
    extra_train_csvs=(),
    preset: str = "baseline",
) -> dict:
    extra_train_csvs = list(extra_train_csvs)
    ensure_distinct([train_csv, heldout_csv, *extra_train_csvs])
    train_w5 = full_window_rows(read_rows(train_csv))
    for extra in extra_train_csvs:
        train_w5 += full_window_rows(read_rows(extra))
    heldout_w5 = full_window_rows(read_rows(heldout_csv))
    cols = training_columns(include_version)
    max_samples = len(train_w5) if max_samples_all else "auto"
    model = fit_model(
        matrix_for_model(train_w5, cols, log1p_columns), n_estimators=n_estimators, max_samples=max_samples
    )
    thresholds = calibrate_thresholds(
        anomaly_scores(model, matrix_for_model(heldout_w5, cols, log1p_columns))
    )
    meta = build_meta(
        include_version=include_version,
        thresholds=thresholds,
        train_rows=len(train_w5),
        heldout_rows=len(heldout_w5),
        train_csv_sha256=sha256_file(train_csv),
        heldout_csv_sha256=sha256_file(heldout_csv),
        log1p_columns=log1p_columns,
        n_estimators=n_estimators,
        max_samples=max_samples,
        extra_train_csv_sha256=[sha256_file(p) for p in extra_train_csvs],
    )
    meta["preset"] = preset
    return save_model(model, meta, out_dir)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Train and calibrate the Isolation Forest (Phase 14).")
    p.add_argument("--version-columns", choices=("yes", "no"), required=True,
                   help="Use the two version columns? The answer comes from the #68 gate.")
    p.add_argument("--train", type=Path, default=DEFAULT_OUT / TRAIN_FILE)
    p.add_argument("--heldout", type=Path, default=DEFAULT_OUT / NORMAL_FILE)
    p.add_argument("--preset", choices=tuple(PRESETS), default="baseline",
                   help="baseline = Stage 1 model; v4 = the variant selected on seed 45 (#139, #140).")
    p.add_argument("--extra-dirs", type=Path, nargs="*", default=None,
                   help="v4 only: folders with extra normal files (default: seed46, seed47, seed48).")
    p.add_argument("--out", type=Path, default=MODELS_DIR)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    extras = ([d / NORMAL_FILE for d in args.extra_dirs] if args.extra_dirs is not None
              else default_extra_files(args.preset))
    if extras and args.preset != "v4":
        print("Extra training files need --preset v4.")
        return 1
    try:
        meta = train_and_save(args.train, args.heldout, args.out, include_version=args.version_columns == "yes",
                              extra_train_csvs=extras, preset=args.preset, **PRESETS[args.preset])
    except FileNotFoundError as exc:
        print(f"Missing file: {exc.filename}. Run the Phase 13 dataset_builder (seeds 43, 46-48) and train_export first.")
        return 1
    except ValueError as exc:
        print(f"Cannot train: {exc}")
        return 1
    size_mb = (Path(args.out) / MODEL_FILE).stat().st_size / (1024 * 1024)
    print(f"Wrote model to {args.out}")
    print(f"  preset: {meta['preset']}  n_estimators: {meta['n_estimators']}  max_samples: {meta['max_samples']}")
    print(f"  include_version: {meta['include_version']}  features: {len(meta['feature_columns'])}  "
          f"log1p columns: {len(meta['log1p_columns'])}")
    print(f"  train rows (window_len == 5): {meta['train_rows']}  (extra files: {len(meta['extra_train_csv_sha256'])})")
    print(f"  held-out normal rows used for thresholds: {meta['heldout_rows']}")
    print(f"  MEDIUM threshold (p{meta['medium_percentile']}): {meta['thresholds']['medium']:.6f}")
    print(f"  HIGH threshold   (p{meta['high_percentile']}): {meta['thresholds']['high']:.6f}")
    print(f"  model file: {size_mb:.1f} MB")
    print(f"  model sha256: {meta['model_sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
