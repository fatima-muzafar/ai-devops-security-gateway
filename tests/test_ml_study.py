"""
Phase 14 accuracy improvement study (decisions.md #135, #136, #138).
File-based (tmp_path); nothing touches the DB. Expected values are worked out by hand.
"""
import csv
import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from ml.data.dataset_builder import ANOMALY_FILE, CSV_COLUMNS, NORMAL_FILE
from ml.evaluation import improvement_study as study
from ml.evaluation import phase14_report as report
from ml.features.window_features import FEATURE_NAMES
from ml.training import isolation_forest as iso


def _row(rng=None, *, window_len=5, scenario="normal", label_group="normal", sequence_id="", lo=0.0, hi=5.0, **over):
    row = {c: "" for c in CSV_COLUMNS}
    for name in FEATURE_NAMES:
        row[name] = 0 if rng is None else round(float(rng.uniform(lo, hi)), 6)
    row.update(window_len=window_len, scenario=scenario, label_group=label_group, sequence_id=sequence_id)
    row.update(over)
    return row


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


# ---------- matrix_for_model ----------

def test_matrix_for_model_applies_log1p_to_the_named_columns_only():
    rows = [{"a": 1, "b": 0, "c": 2}, {"a": 3, "b": 3, "c": 4}]
    X = iso.matrix_for_model(rows, ["a", "b", "c"], ("b",))
    assert X[:, 0].tolist() == [1.0, 3.0]
    assert X[:, 2].tolist() == [2.0, 4.0]
    assert X[0, 1] == 0.0
    assert X[1, 1] == pytest.approx(math.log(4))
    assert rows[1]["b"] == 3  # the input rows are not changed


def test_matrix_for_model_without_log1p_equals_matrix_from_rows():
    rows = [{"a": 1.5, "b": 2}, {"a": 3, "b": 4.25}]
    assert np.array_equal(iso.matrix_for_model(rows, ["a", "b"]), iso.matrix_from_rows(rows, ["a", "b"]))
    assert iso.matrix_for_model([], ["a", "b"], ("a",)).shape == (0, 2)


def test_matrix_for_model_rejects_unknown_and_negative_columns():
    with pytest.raises(ValueError, match="not one of the model columns"):
        iso.matrix_for_model([{"a": 1}], ["a"], ("zzz",))
    with pytest.raises(ValueError, match="negative"):
        iso.matrix_for_model([{"a": -1}], ["a"], ("a",))


def test_log1p_columns_constant_is_the_five_columns_of_decision_136():
    assert iso.LOG1P_COLUMNS == (
        "requests_10m", "requests_60m", "state_changes_60m", "restarts_10m", "mean_gap_seconds_w5",
    )
    assert set(iso.LOG1P_COLUMNS) <= set(iso.training_columns(False))


# ---------- fit options, meta, load ----------

def test_fit_model_options_change_the_forest():
    X = np.random.default_rng(0).normal(size=(300, 4))
    default = iso.fit_model(X)
    assert len(default.estimators_) == 200
    assert default.max_samples_ == 256
    custom = iso.fit_model(X, n_estimators=7, max_samples=50)
    assert len(custom.estimators_) == 7
    assert custom.max_samples_ == 50
    assert iso.fit_model(X, max_samples=300).max_samples_ == 300


def _meta(**kw):
    return iso.build_meta(
        include_version=False, thresholds=iso.Thresholds(0.5, 0.6), train_rows=300, heldout_rows=10,
        train_csv_sha256="a" * 64, heldout_csv_sha256="b" * 64, **kw,
    )


def test_build_meta_defaults_keep_todays_values_and_new_keys_are_recorded():
    m = _meta()
    assert (m["n_estimators"], m["max_samples"], m["log1p_columns"], m["extra_train_csv_sha256"]) == (200, "auto", [], [])
    m2 = _meta(log1p_columns=("requests_10m",), n_estimators=300, max_samples=1828, extra_train_csv_sha256=["c" * 64])
    assert (m2["n_estimators"], m2["max_samples"]) == (300, 1828)
    assert m2["log1p_columns"] == ["requests_10m"]
    assert m2["extra_train_csv_sha256"] == ["c" * 64]


def test_load_model_returns_log1p_columns_and_rejects_a_bad_entry(tmp_path):
    model = iso.fit_model(np.random.default_rng(1).normal(size=(300, 17)))
    iso.save_model(model, _meta(log1p_columns=("requests_10m", "mean_gap_seconds_w5")), tmp_path)
    assert iso.load_model(tmp_path).log1p_columns == ("requests_10m", "mean_gap_seconds_w5")
    meta_path = tmp_path / iso.META_FILE
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["log1p_columns"] = ["not_a_column"]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(iso.ModelFileError, match="log1p_columns"):
        iso.load_model(tmp_path)


def test_a_model_saved_without_the_new_keys_still_loads_with_empty_log1p(tmp_path):
    model = iso.fit_model(np.random.default_rng(2).normal(size=(300, 17)))
    iso.save_model(model, _meta(), tmp_path)
    meta_path = tmp_path / iso.META_FILE
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    del meta["log1p_columns"]
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    assert iso.load_model(tmp_path).log1p_columns == ()


# ---------- the report uses the transform ----------

def test_report_evaluate_applies_the_models_log1p(monkeypatch):
    monkeypatch.setattr(report, "anomaly_scores", lambda model, X: X[:, 0])
    loaded = SimpleNamespace(
        model=None, columns=iso.training_columns(False), thresholds=iso.Thresholds(1.3, 1.5),
        log1p_columns=("requests_10m",),
    )
    normals = [_row(requests_10m=v) for v in (1, 3, 4)]
    result = report.evaluate(loaded, normals, [])
    # log1p: 1 -> 0.693 LOW, 3 -> 1.386 MEDIUM, 4 -> 1.609 HIGH (without the transform: 1 LOW, 3 and 4 HIGH)
    assert result["normal_levels"] == {"LOW": 1, "MEDIUM": 1, "HIGH": 1}
    plain = SimpleNamespace(model=None, columns=iso.training_columns(False), thresholds=iso.Thresholds(1.3, 1.5))
    assert report.evaluate(plain, normals, [])["normal_levels"] == {"LOW": 1, "MEDIUM": 0, "HIGH": 2}


# ---------- selection rule and guards ----------

def _r(name, accuracy, fpr):
    return {"name": name, "accuracy": accuracy, "fpr_medium_plus": fpr}


def test_select_variant_rule():
    results = [_r("V0", 0.60, 0.02), _r("V1", 0.70, 0.025), _r("V2", 0.72, 0.031), _r("V3", 0.70, 0.02)]
    assert study.select_variant(results) == "V1"  # V2 is above the FPR ceiling; V1 and V3 tie -> the earlier one
    assert study.select_variant([_r("V0", 0.5, 0.03), _r("V1", 0.4, 0.01)]) == "V0"  # equal to the ceiling is allowed
    assert study.select_variant([_r("V0", 0.9, 0.0301)]) is None
    assert study.select_variant([]) is None


def test_variant_list_matches_decision_136():
    assert [v.name for v in study.VARIANTS] == ["V0", "V1", "V2", "V3", "V4"]
    by = {v.name: v for v in study.VARIANTS}
    assert by["V0"].log1p == () and by["V0"].n_estimators == 200 and not by["V0"].max_samples_all
    assert by["V1"].log1p == iso.LOG1P_COLUMNS and by["V1"].n_estimators == 200
    assert by["V2"].log1p == () and by["V2"].n_estimators == 300 and by["V2"].max_samples_all
    assert by["V3"].log1p == iso.LOG1P_COLUMNS and by["V3"].n_estimators == 300 and not by["V3"].use_extra
    assert by["V4"].use_extra and by["V4"].max_samples_all
    assert study.FPR_CEILING == 0.03 and study.ACCURACY_TARGET == 0.75


def test_ensure_distinct_stops_on_identical_files(tmp_path):
    a, b, c = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "c.csv"
    a.write_text("x\n1\n", encoding="utf-8")
    b.write_text("x\n2\n", encoding="utf-8")
    c.write_text("x\n1\n", encoding="utf-8")
    study.ensure_distinct([a, b])
    with pytest.raises(ValueError, match="same content"):
        study.ensure_distinct([a, b, c])


def test_the_study_never_saves_a_model():
    text = open(study.__file__, encoding="utf-8").read()
    assert "save_model" not in text
    assert "MODELS_DIR" not in text


# ---------- end to end on tiny data ----------

def _setup(tmp_path, *, extra_count=2):
    rng = np.random.default_rng(31)
    train, cal = tmp_path / "train.csv", tmp_path / "cal.csv"
    _write_csv(train, [_row(rng) for _ in range(120)])
    _write_csv(cal, [_row(rng) for _ in range(60)])
    val = tmp_path / "seed45"
    val.mkdir()
    _write_csv(val / NORMAL_FILE, [_row(rng) for _ in range(50)] + [_row(rng, window_len=2) for _ in range(3)])
    anomalies = (
        [_row(rng, lo=20, hi=30, scenario="read_flood", label_group="ml_only", sequence_id="read_flood-000") for _ in range(4)]
        + [_row(rng, lo=20, hi=30, scenario="staged_evading", label_group="staged", sequence_id="staged_evading-000") for _ in range(3)]
        + [_row(rng, lo=20, hi=30, scenario="restart_burst", label_group="rule_catchable", sequence_id="restart_burst-000") for _ in range(2)]
    )
    _write_csv(val / ANOMALY_FILE, anomalies)
    extras = []
    for k in range(extra_count):
        d = tmp_path / f"extra{k}"
        d.mkdir()
        _write_csv(d / NORMAL_FILE, [_row(rng) for _ in range(40)])
        extras.append(d)
    return train, cal, val, extras


def test_main_end_to_end_runs_five_variants_and_writes_json(tmp_path, capsys):
    train, cal, val, extras = _setup(tmp_path)
    code = study.main(["--train", str(train), "--calibration", str(cal), "--validation-dir", str(val),
                       "--extra-dirs", *[str(d) for d in extras]])
    assert code == 0
    printed = capsys.readouterr().out
    assert "Accuracy improvement study" in printed
    assert "SELECTED" in printed
    data = json.loads((val / "study" / "variants.json").read_text(encoding="utf-8"))
    assert [v["name"] for v in data["variants"]] == ["V0", "V1", "V2", "V3", "V4"]
    by = {v["name"]: v for v in data["variants"]}
    assert by["V0"]["train_rows"] == 120
    assert by["V3"]["train_rows"] == 120
    assert by["V4"]["train_rows"] == 200          # 120 + 2 files x 40 rows
    assert by["V2"]["settings"]["max_samples"] == 120
    assert by["V4"]["settings"]["max_samples"] == 200
    assert by["V0"]["settings"]["max_samples"] == "auto"
    assert by["V1"]["settings"]["log1p_columns"] == list(iso.LOG1P_COLUMNS)
    for v in data["variants"]:
        c = v["counts"]
        assert c["tp"] + c["fn"] == 7              # 4 ml_only + 3 staged rows
        assert c["fp"] + c["tn"] == 53             # all normal rows, short windows included
        assert v["thresholds"]["medium"] <= v["thresholds"]["high"]
        assert set(v["episode_rate"]) == {"read_flood", "staged_evading", "restart_burst"}
    sel = data["selection"]
    assert sel["accuracy_target"] == 0.75
    assert sel["selected"] in {None, "V0", "V1", "V2", "V3", "V4"}
    assert len(data["inputs"]["extra_csv_sha256"]) == 2
    assert not (tmp_path / "models").exists()


def test_main_stops_when_a_data_file_is_a_copy(tmp_path, capsys):
    train, cal, val, extras = _setup(tmp_path)
    (extras[0] / NORMAL_FILE).write_bytes((val / NORMAL_FILE).read_bytes())
    code = study.main(["--train", str(train), "--calibration", str(cal), "--validation-dir", str(val),
                       "--extra-dirs", *[str(d) for d in extras]])
    assert code == 1
    assert "same content" in capsys.readouterr().out
    assert not (val / "study").exists()


def test_main_reports_missing_files_instead_of_crashing(tmp_path, capsys):
    train, cal, val, extras = _setup(tmp_path)
    code = study.main(["--train", str(train), "--calibration", str(cal), "--validation-dir", str(val),
                       "--extra-dirs", str(tmp_path / "nope")])
    assert code == 1
    assert "Missing file" in capsys.readouterr().out
