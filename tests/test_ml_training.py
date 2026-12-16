"""
Phase 14 Stage 1 (decisions.md #124-#128, #132): Isolation Forest library, train CLI logic and the #68 gate.
File-based (tmp_path); nothing touches the DB. Expected values are worked out by hand.
"""
import csv
import json
from pathlib import Path

import numpy as np
import pytest
import sklearn

from app.database.enums import RiskLevel
from ml.data.dataset_builder import CSV_COLUMNS
from ml.features.window_features import FEATURE_NAMES
from ml.training import gate_68, isolation_forest as iso, train_model


def _row(rng, *, window_len=5, scenario="normal", label_group="normal", delta=0, **over):
    row = {c: "" for c in CSV_COLUMNS}
    row.update(scenario=scenario, label_group=label_group, window_len=window_len)
    for name in FEATURE_NAMES:
        row[name] = round(float(rng.uniform(0, 5)), 6)
    row["version_change_delta"] = delta
    row["version_delta_max_w5"] = delta
    row.update(over)
    return row


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _saved_model(tmp_path, *, n_cols=17, include_version=False):
    rng = np.random.default_rng(1)
    model = iso.fit_model(rng.normal(size=(300, n_cols)))
    meta = iso.build_meta(
        include_version=include_version,
        thresholds=iso.Thresholds(0.5, 0.6),
        train_rows=300,
        heldout_rows=10,
        train_csv_sha256="a" * 64,
        heldout_csv_sha256="b" * 64,
    )
    full_meta = iso.save_model(model, meta, tmp_path)
    return model, full_meta


# ---------- columns and labels ----------

def test_training_columns_have_19_or_17_entries_and_no_label_column():
    with_v = iso.training_columns(True)
    without_v = iso.training_columns(False)
    assert len(with_v) == 19
    assert len(without_v) == 17
    assert set(with_v) == set(FEATURE_NAMES)
    assert "version_change_delta" not in without_v
    assert "version_delta_max_w5" not in without_v
    assert not set(with_v) & set(iso.LABEL_COLUMNS)
    assert "window_len" not in with_v


def test_training_columns_refuses_a_label_column(monkeypatch):
    monkeypatch.setattr(iso, "feature_columns", lambda include_version: ["requests_10m", "scenario"])
    with pytest.raises(ValueError, match="scenario"):
        iso.training_columns(True)


def test_fit_input_built_from_rows_with_label_columns_has_only_feature_columns():
    rng = np.random.default_rng(2)
    rows = [_row(rng) for _ in range(40)]
    assert rows[0]["scenario"] == "normal"  # the label columns ARE in the rows ...
    cols = iso.training_columns(False)
    X = iso.matrix_from_rows(rows, cols)
    assert X.shape == (40, 17)  # ... but only the 17 feature columns reach the model
    model = iso.fit_model(X)
    assert model.n_features_in_ == 17


def test_training_code_never_names_the_anomalies_file_or_imports_data_builders():
    iso_text = Path(iso.__file__).read_text(encoding="utf-8")
    train_text = Path(train_model.__file__).read_text(encoding="utf-8")
    for text in (iso_text, train_text):
        assert "anomalies_features" not in text
        assert "ANOMALY_FILE" not in text
    import_lines = [ln for ln in iso_text.splitlines() if ln.startswith(("from ", "import "))]
    assert not [ln for ln in import_lines if "ml.data" in ln or "app.database.models" in ln]


# ---------- rows and matrices ----------

def test_full_window_rows_keeps_only_window_len_5():
    rng = np.random.default_rng(3)
    rows = [_row(rng, window_len=5), _row(rng, window_len=3), _row(rng, window_len="5"), _row(rng, window_len=1)]
    assert len(iso.full_window_rows(rows)) == 2


def test_matrix_from_rows_values_and_empty_shape():
    rows = [{"a": "1.5", "b": "2"}, {"a": 3, "b": 4.25}]
    X = iso.matrix_from_rows(rows, ["a", "b"])
    assert X.tolist() == [[1.5, 2.0], [3.0, 4.25]]
    assert iso.matrix_from_rows([], ["a", "b", "c"]).shape == (0, 3)


# ---------- thresholds and levels ----------

def test_calibrate_thresholds_exact_percentiles_of_0_to_100():
    t = iso.calibrate_thresholds(np.arange(101))
    assert t == iso.Thresholds(medium=98.0, high=99.5)


def test_calibrate_thresholds_rejects_empty_scores():
    with pytest.raises(ValueError):
        iso.calibrate_thresholds([])


def test_thresholds_reject_medium_above_high():
    with pytest.raises(ValueError):
        iso.Thresholds(medium=2.0, high=1.0)
    assert iso.Thresholds(medium=1.0, high=1.0).high == 1.0  # equal is allowed


@pytest.mark.parametrize(
    "score, expected",
    [
        (0.0, RiskLevel.LOW),
        (97.99, RiskLevel.LOW),
        (98.0, RiskLevel.MEDIUM),
        (99.49, RiskLevel.MEDIUM),
        (99.5, RiskLevel.HIGH),
        (500.0, RiskLevel.HIGH),
    ],
)
def test_score_to_level_boundaries(score, expected):
    assert iso.score_to_level(score, iso.Thresholds(98.0, 99.5)) is expected


# ---------- the model ----------

def test_far_outlier_scores_higher_than_the_centre_and_training_is_deterministic():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(500, 4))
    model = iso.fit_model(X)
    probe = np.array([[10.0, 10.0, 10.0, 10.0], [0.0, 0.0, 0.0, 0.0]])
    scores = iso.anomaly_scores(model, probe)
    assert scores[0] > scores[1]
    again = iso.anomaly_scores(iso.fit_model(X), probe)
    assert np.array_equal(scores, again)


def test_fit_model_rejects_zero_rows():
    with pytest.raises(ValueError):
        iso.fit_model(np.empty((0, 3)))


# ---------- save and load ----------

def test_save_then_load_roundtrip_gives_identical_scores_and_meta(tmp_path):
    model, meta = _saved_model(tmp_path)
    loaded = iso.load_model(tmp_path)
    probe = np.random.default_rng(5).normal(size=(20, 17))
    assert np.array_equal(iso.anomaly_scores(model, probe), iso.anomaly_scores(loaded.model, probe))
    assert loaded.columns == iso.training_columns(False)
    assert loaded.thresholds == iso.Thresholds(0.5, 0.6)
    assert meta["model_sha256"] == iso.sha256_file(tmp_path / iso.MODEL_FILE)
    assert meta["sklearn_version"] == sklearn.__version__
    assert meta["n_estimators"] == 200
    assert meta["random_state"] == 42
    assert loaded.meta["train_rows"] == 300


def test_load_rejects_a_tampered_model_file(tmp_path):
    _saved_model(tmp_path)
    path = tmp_path / iso.MODEL_FILE
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    path.write_bytes(bytes(data))
    with pytest.raises(iso.ModelFileError, match="sha256"):
        iso.load_model(tmp_path)


def test_load_rejects_missing_files(tmp_path):
    with pytest.raises(iso.ModelFileError, match=iso.META_FILE):
        iso.load_model(tmp_path)
    _saved_model(tmp_path)
    (tmp_path / iso.MODEL_FILE).unlink()
    with pytest.raises(iso.ModelFileError, match=iso.MODEL_FILE):
        iso.load_model(tmp_path)


def _edit_meta(tmp_path, **changes):
    p = tmp_path / iso.META_FILE
    meta = json.loads(p.read_text(encoding="utf-8"))
    meta.update(changes)
    p.write_text(json.dumps(meta), encoding="utf-8")


def test_load_rejects_another_sklearn_version(tmp_path):
    _saved_model(tmp_path)
    _edit_meta(tmp_path, sklearn_version="0.0.0")
    with pytest.raises(iso.ModelFileError, match="scikit-learn"):
        iso.load_model(tmp_path)


def test_load_rejects_feature_columns_that_do_not_match_the_model(tmp_path):
    _saved_model(tmp_path)
    _edit_meta(tmp_path, feature_columns=["requests_10m", "requests_60m"])
    with pytest.raises(iso.ModelFileError, match="do not match"):
        iso.load_model(tmp_path)


def test_load_rejects_bad_thresholds_in_meta(tmp_path):
    _saved_model(tmp_path)
    _edit_meta(tmp_path, thresholds={"medium": 2.0, "high": 1.0})
    with pytest.raises(iso.ModelFileError, match="thresholds"):
        iso.load_model(tmp_path)


def test_load_rejects_unreadable_meta(tmp_path):
    (tmp_path / iso.META_FILE).write_text("not json", encoding="utf-8")
    with pytest.raises(iso.ModelFileError):
        iso.load_model(tmp_path)


# ---------- train CLI logic ----------

def test_train_and_save_uses_only_full_windows_and_records_hashes(tmp_path):
    rng = np.random.default_rng(7)
    train = [_row(rng) for _ in range(120)] + [_row(rng, window_len=3) for _ in range(5)]
    heldout = [_row(rng) for _ in range(60)] + [_row(rng, window_len=2) for _ in range(4)]
    train_csv, held_csv = tmp_path / "t.csv", tmp_path / "h.csv"
    _write_csv(train_csv, train)
    _write_csv(held_csv, heldout)
    out = tmp_path / "models"
    meta = train_model.train_and_save(train_csv, held_csv, out, include_version=False)
    assert meta["train_rows"] == 120
    assert meta["heldout_rows"] == 60
    assert meta["include_version"] is False
    assert len(meta["feature_columns"]) == 17
    assert meta["train_csv_sha256"] == iso.sha256_file(train_csv)
    assert meta["heldout_csv_sha256"] == iso.sha256_file(held_csv)
    assert meta["thresholds"]["medium"] <= meta["thresholds"]["high"]
    loaded = iso.load_model(out)
    assert loaded.thresholds.medium == meta["thresholds"]["medium"]
    # with the same inputs the thresholds are the same (deterministic training, #126)
    again = train_model.train_and_save(train_csv, held_csv, tmp_path / "models2", include_version=False)
    assert again["thresholds"] == meta["thresholds"]


def test_train_cli_requires_an_explicit_version_choice():
    with pytest.raises(SystemExit):
        train_model.parse_args([])
    assert train_model.parse_args(["--version-columns", "no"]).version_columns == "no"
    with pytest.raises(SystemExit):
        train_model.parse_args(["--version-columns", "maybe"])


# ---------- the #68 gate ----------

@pytest.mark.parametrize(
    "with_rate, without_rate, expected",
    [
        (24 / 30, 15 / 30, True),   # exactly 0.80 and exactly +0.30
        (27 / 30, 18 / 30, True),   # 0.9 - 0.6 = 0.3 (floating point: 0.30000000000000004)
        (0.79, 0.0, False),         # below 0.80
        (0.9, 0.65, False),         # lift only 0.25
        (1.0, 0.71, False),         # lift only 0.29
        (1.0, 0.0, True),
    ],
)
def test_gate_verdict_table(with_rate, without_rate, expected):
    assert gate_68.gate_verdict(with_rate, without_rate) is expected


def test_run_gate_counts_rows_by_jump_size_and_ignores_other_scenarios():
    rng = np.random.default_rng(11)
    train = [_row(rng, delta=int(rng.integers(0, 2))) for _ in range(150)]
    heldout = [_row(rng, delta=int(rng.integers(0, 2))) for _ in range(80)]
    jumps = [_row(rng, scenario="version_jump_deploy", label_group="ml_only", delta=d) for d in (5, 5, 10, 10, 50, 50)]
    short = [_row(rng, scenario="version_jump_deploy", label_group="ml_only", delta=50, window_len=3) for _ in range(2)]
    other = [_row(rng, scenario="read_flood", label_group="ml_only") for _ in range(3)]
    result = gate_68.run_gate(train, heldout, jumps + short + other)
    assert result["jump_rows_total"] == 8
    assert result["jump_rows_scored"] == 6
    assert result["jump_rows_abstained"] == 2
    assert set(result["runs"]) == {"with_version", "without_version"}
    for run in result["runs"].values():
        assert {s: d["rows"] for s, d in run["per_jump_size"].items()} == {5: 2, 10: 2, 50: 2}
        assert sum(d["hits"] for d in run["per_jump_size"].values()) == run["hits"]
        assert 0 <= run["hits"] <= 6
        assert run["hit_rate"] == run["hits"] / 6
    assert isinstance(result["pass"], bool)
    assert result["pass"] == gate_68.gate_verdict(
        result["runs"]["with_version"]["hit_rate"], result["runs"]["without_version"]["hit_rate"]
    )


def test_run_gate_fails_clearly_without_scored_jump_rows():
    rng = np.random.default_rng(12)
    rows = [_row(rng) for _ in range(20)]
    with pytest.raises(ValueError, match="version_jump_deploy"):
        gate_68.run_gate(rows, rows, [_row(rng, scenario="read_flood")])


def test_format_gate_prints_the_verdict_and_per_size_counts():
    run = {"threshold": 1.25, "hits": 3, "hit_rate": 0.5, "per_jump_size": {5: {"rows": 2, "hits": 1}}}
    result = {
        "jump_rows_total": 8, "jump_rows_scored": 6, "jump_rows_abstained": 2, "percentile": 99.0,
        "runs": {"with_version": run, "without_version": run}, "pass": False,
    }
    text = gate_68.format_gate(result)
    assert "8 total, 6 scored (window_len == 5), 2 abstained" in text
    assert "hits 3/6 = 0.500" in text
    assert "jump 5: 1/2" in text
    assert text.splitlines()[-1] == "VERDICT: FAIL (drop the version columns, #124)"
    result["pass"] = True
    assert gate_68.format_gate(result).splitlines()[-1] == "VERDICT: PASS (keep the version columns)"
