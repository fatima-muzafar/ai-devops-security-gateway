"""
Phase 14 Stage 1: Isolation Forest library (decisions.md #125, #126, #127, #128, #132).

No CLI, no DB and no dataset_builder import, so the Gateway can import this module later (Stage 3).
The model is trained on NORMAL rows only and sees ONLY the columns from training_columns(): the label
columns (scenario, label_group, ...) can never reach fit().
Anomaly score = -score_samples (higher = more strange). Levels come from two thresholds (#127).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest

from app.database.enums import RiskLevel
from ml.features.window_features import WINDOW_N, feature_columns

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
MODEL_FILE = "isolation_forest.joblib"
META_FILE = "model_meta.json"

N_ESTIMATORS = 200
RANDOM_STATE = 42
MEDIUM_PERCENTILE = 98.0
HIGH_PERCENTILE = 99.5

LABEL_COLUMNS = ("sequence_id", "scenario", "label_group", "step_index")

# Heavy-tailed count/gap columns for the optional log1p transform (decisions.md #136, #138).
LOG1P_COLUMNS = (
    "requests_10m",
    "requests_60m",
    "state_changes_60m",
    "restarts_10m",
    "mean_gap_seconds_w5",
)


class ModelFileError(Exception):
    """The model or its meta file is missing, damaged, tampered with or from another sklearn version."""


@dataclass(frozen=True)
class Thresholds:
    medium: float
    high: float

    def __post_init__(self) -> None:
        if not self.medium <= self.high:
            raise ValueError(f"medium threshold {self.medium} must be <= high threshold {self.high}.")


@dataclass(frozen=True)
class LoadedModel:
    model: IsolationForest
    meta: dict
    columns: list[str]
    thresholds: Thresholds
    log1p_columns: tuple = ()


def training_columns(include_version: bool) -> list[str]:
    cols = feature_columns(include_version)
    clash = set(cols) & set(LABEL_COLUMNS)
    if clash:
        raise ValueError(f"Label columns must never be model features: {sorted(clash)}")
    return cols


def read_rows(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def full_window_rows(rows: list[dict]) -> list[dict]:
    """Rows with a full N = 5 window. Shorter windows are not scored by the model (#128)."""
    return [r for r in rows if int(float(r["window_len"])) == WINDOW_N]


def matrix_from_rows(rows: list[dict], columns: list[str]) -> np.ndarray:
    if not rows:
        return np.empty((0, len(columns)), dtype=float)
    return np.array([[float(r[c]) for c in columns] for r in rows], dtype=float)


def matrix_for_model(rows: list[dict], columns: list[str], log1p_columns=()) -> np.ndarray:
    """The ONE place where the optional log1p transform is applied (#136, #138)."""
    X = matrix_from_rows(rows, columns)
    for name in log1p_columns:
        if name not in columns:
            raise ValueError(f"log1p column {name!r} is not one of the model columns.")
        j = columns.index(name)
        if X.shape[0] and X[:, j].min() < 0:
            raise ValueError(f"log1p column {name!r} has a negative value.")
        X[:, j] = np.log1p(X[:, j])
    return X


def fit_model(
    X: np.ndarray,
    *,
    seed: int = RANDOM_STATE,
    n_estimators: int = N_ESTIMATORS,
    max_samples="auto",
) -> IsolationForest:
    if X.shape[0] == 0:
        raise ValueError("Cannot train on zero rows.")
    return IsolationForest(
        n_estimators=n_estimators, random_state=seed, max_samples=max_samples, n_jobs=1
    ).fit(X)


def anomaly_scores(model: IsolationForest, X: np.ndarray) -> np.ndarray:
    return -model.score_samples(X)


def calibrate_thresholds(
    normal_scores,
    medium_percentile: float = MEDIUM_PERCENTILE,
    high_percentile: float = HIGH_PERCENTILE,
) -> Thresholds:
    scores = np.asarray(normal_scores, dtype=float)
    if scores.size == 0:
        raise ValueError("Cannot calibrate on zero scores.")
    return Thresholds(
        medium=float(np.percentile(scores, medium_percentile)),
        high=float(np.percentile(scores, high_percentile)),
    )


def score_to_level(score: float, thresholds: Thresholds) -> RiskLevel:
    if score >= thresholds.high:
        return RiskLevel.HIGH
    if score >= thresholds.medium:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def build_meta(
    *,
    include_version: bool,
    thresholds: Thresholds,
    train_rows: int,
    heldout_rows: int,
    train_csv_sha256: str,
    heldout_csv_sha256: str,
    seed: int = RANDOM_STATE,
    log1p_columns=(),
    n_estimators: int = N_ESTIMATORS,
    max_samples="auto",
    extra_train_csv_sha256=(),
) -> dict:
    return {
        "model_file": MODEL_FILE,
        "include_version": include_version,
        "feature_columns": training_columns(include_version),
        "n_estimators": n_estimators,
        "max_samples": max_samples,
        "log1p_columns": list(log1p_columns),
        "extra_train_csv_sha256": list(extra_train_csv_sha256),
        "random_state": seed,
        "medium_percentile": MEDIUM_PERCENTILE,
        "high_percentile": HIGH_PERCENTILE,
        "thresholds": {"medium": thresholds.medium, "high": thresholds.high},
        "train_rows": train_rows,
        "heldout_rows": heldout_rows,
        "train_csv_sha256": train_csv_sha256,
        "heldout_csv_sha256": heldout_csv_sha256,
        "sklearn_version": sklearn.__version__,
    }


def save_model(model: IsolationForest, meta: dict, out_dir: Path = MODELS_DIR) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    model_path = out_dir / MODEL_FILE
    joblib.dump(model, model_path)
    full_meta = {**meta, "model_sha256": sha256_file(model_path)}
    (out_dir / META_FILE).write_text(json.dumps(full_meta, indent=2) + "\n", encoding="utf-8")
    return full_meta


def load_model(models_dir: Path = MODELS_DIR) -> LoadedModel:
    models_dir = Path(models_dir)
    try:
        meta = json.loads((models_dir / META_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelFileError(f"Cannot read {META_FILE}: {exc}") from exc
    if not isinstance(meta, dict):
        raise ModelFileError(f"{META_FILE} is not a JSON object.")
    try:
        data = (models_dir / MODEL_FILE).read_bytes()
    except OSError as exc:
        raise ModelFileError(f"Cannot read {MODEL_FILE}: {exc}") from exc
    expected = meta.get("model_sha256")
    if not isinstance(expected, str) or sha256_bytes(data) != expected:
        raise ModelFileError("Model file sha256 does not match the meta file.")
    if meta.get("sklearn_version") != sklearn.__version__:
        raise ModelFileError(
            f"Model was trained with scikit-learn {meta.get('sklearn_version')!r}, "
            f"installed is {sklearn.__version__!r}."
        )
    try:
        model = joblib.load(io.BytesIO(data))
    except Exception as exc:  # unpickling can fail in many ways
        raise ModelFileError(f"Cannot unpickle the model: {exc}") from exc
    if not isinstance(model, IsolationForest):
        raise ModelFileError("The model file is not an IsolationForest.")
    columns = meta.get("feature_columns")
    if not isinstance(columns, list) or model.n_features_in_ != len(columns):
        raise ModelFileError("Meta feature_columns do not match the model.")
    log1p = meta.get("log1p_columns", [])
    if not isinstance(log1p, list) or any(c not in columns for c in log1p):
        raise ModelFileError("Meta log1p_columns do not match feature_columns.")
    try:
        thresholds = Thresholds(
            float(meta["thresholds"]["medium"]), float(meta["thresholds"]["high"])
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ModelFileError(f"Bad thresholds in meta: {exc}") from exc
    return LoadedModel(
        model=model, meta=meta, columns=columns, thresholds=thresholds, log1p_columns=tuple(log1p)
    )
