"""
Phase 14 Stage 2b-2 (decisions.md #139, #140): the final V4 model build and the extra-file guard.
File-based (tmp_path); nothing touches the DB. The model sizes are tiny, so the tests are fast.
"""
import csv

import numpy as np
import pytest

from ml.data.dataset_builder import CSV_COLUMNS, DEFAULT_OUT, NORMAL_FILE
from ml.evaluation import improvement_study as study
from ml.evaluation import phase14_report as report
from ml.features.window_features import FEATURE_NAMES
from ml.training import isolation_forest as iso
from ml.training import train_model


def _rows(rng, n, window_len=5):
    out = []
    for _ in range(n):
        row = {c: "" for c in CSV_COLUMNS}
        for name in FEATURE_NAMES:
            row[name] = round(float(rng.uniform(0, 5)), 6)
        row.update(window_len=window_len, scenario="normal", label_group="normal")
        out.append(row)
    return out


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _files(tmp_path, n_extra=2):
    rng = np.random.default_rng(41)
    train, held = tmp_path / "train.csv", tmp_path / "held.csv"
    _write_csv(train, _rows(rng, 120) + _rows(rng, 5, window_len=3))
    _write_csv(held, _rows(rng, 60))
    extra_dirs = []
    for k in range(n_extra):
        d = tmp_path / f"extra{k}"
        d.mkdir()
        _write_csv(d / NORMAL_FILE, _rows(rng, 40))
        extra_dirs.append(d)
    return train, held, extra_dirs


V4 = {"log1p_columns": iso.LOG1P_COLUMNS, "n_estimators": 300, "max_samples_all": True}


def test_v4_preset_matches_the_study_variant_and_baseline_matches_stage_1():
    v4 = next(v for v in study.VARIANTS if v.name == "V4")
    p = train_model.PRESETS["v4"]
    assert p["log1p_columns"] == v4.log1p == iso.LOG1P_COLUMNS
    assert p["n_estimators"] == v4.n_estimators == 300
    assert p["max_samples_all"] is v4.max_samples_all is True
    assert train_model.PRESETS["baseline"] == {"log1p_columns": (), "n_estimators": 200, "max_samples_all": False}
    assert train_model.V4_EXTRA_SEEDS == (46, 47, 48)


def test_default_extra_files_for_v4_are_the_seed_46_to_48_normal_files():
    files = train_model.default_extra_files("v4")
    assert files == [DEFAULT_OUT / "seed46" / NORMAL_FILE, DEFAULT_OUT / "seed47" / NORMAL_FILE,
                     DEFAULT_OUT / "seed48" / NORMAL_FILE]
    assert train_model.default_extra_files("baseline") == []


def test_train_and_save_v4_on_tiny_files_records_the_settings(tmp_path):
    train, held, extra_dirs = _files(tmp_path)
    extras = [d / NORMAL_FILE for d in extra_dirs]
    out = tmp_path / "models"
    meta = train_model.train_and_save(train, held, out, include_version=False, extra_train_csvs=extras,
                                      preset="v4", **V4)
    assert meta["preset"] == "v4"
    assert meta["train_rows"] == 200                     # 120 full windows + 2 x 40; the 5 short rows are left out
    assert meta["heldout_rows"] == 60
    assert meta["n_estimators"] == 300
    assert meta["max_samples"] == 200
    assert meta["log1p_columns"] == list(iso.LOG1P_COLUMNS)
    assert meta["extra_train_csv_sha256"] == [iso.sha256_file(p) for p in extras]
    assert meta["train_csv_sha256"] == iso.sha256_file(train)
    loaded = iso.load_model(out)
    assert loaded.log1p_columns == iso.LOG1P_COLUMNS
    assert len(loaded.model.estimators_) == 300
    assert loaded.model.max_samples_ == 200
    assert loaded.columns == iso.training_columns(False)


def test_saved_thresholds_equal_an_independent_recomputation(tmp_path):
    train, held, extra_dirs = _files(tmp_path)
    extras = [d / NORMAL_FILE for d in extra_dirs]
    meta = train_model.train_and_save(train, held, tmp_path / "m", include_version=False,
                                      extra_train_csvs=extras, preset="v4", **V4)
    cols = iso.training_columns(False)
    rows = iso.full_window_rows(iso.read_rows(train))
    for p in extras:
        rows += iso.full_window_rows(iso.read_rows(p))
    model = iso.fit_model(iso.matrix_for_model(rows, cols, iso.LOG1P_COLUMNS), n_estimators=300, max_samples=len(rows))
    heldout = iso.full_window_rows(iso.read_rows(held))
    thr = iso.calibrate_thresholds(iso.anomaly_scores(model, iso.matrix_for_model(heldout, cols, iso.LOG1P_COLUMNS)))
    assert meta["thresholds"]["medium"] == pytest.approx(thr.medium)
    assert meta["thresholds"]["high"] == pytest.approx(thr.high)


def test_defaults_still_reproduce_the_stage_1_model_settings(tmp_path):
    train, held, _ = _files(tmp_path)
    meta = train_model.train_and_save(train, held, tmp_path / "m", include_version=False)
    assert (meta["preset"], meta["n_estimators"], meta["max_samples"]) == ("baseline", 200, "auto")
    assert meta["log1p_columns"] == [] and meta["extra_train_csv_sha256"] == []
    assert meta["train_rows"] == 120


def test_train_and_save_refuses_identical_files(tmp_path):
    train, held, extra_dirs = _files(tmp_path)
    (extra_dirs[0] / NORMAL_FILE).write_bytes(train.read_bytes())
    with pytest.raises(ValueError, match="same content"):
        train_model.train_and_save(train, held, tmp_path / "m", include_version=False,
                                   extra_train_csvs=[extra_dirs[0] / NORMAL_FILE], preset="v4", **V4)
    held.write_bytes(train.read_bytes())
    with pytest.raises(ValueError, match="same content"):
        train_model.train_and_save(train, held, tmp_path / "m2", include_version=False)


def test_parse_args_preset_and_extra_dirs():
    base = ["--version-columns", "no"]
    assert train_model.parse_args(base).preset == "baseline"
    assert train_model.parse_args(base).extra_dirs is None
    assert train_model.parse_args(base + ["--preset", "v4"]).preset == "v4"
    with pytest.raises(SystemExit):
        train_model.parse_args(base + ["--preset", "v5"])


def test_report_refuses_a_normal_file_that_is_an_extra_training_file(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("a\n1\n", encoding="utf-8")
    meta = {"heldout_csv_sha256": "h", "train_csv_sha256": "t", "extra_train_csv_sha256": ["q", iso.sha256_file(f)]}
    with pytest.raises(ValueError, match="extra training file"):
        report.ensure_unseen(meta, f)
    report.ensure_unseen({"heldout_csv_sha256": "h", "train_csv_sha256": "t", "extra_train_csv_sha256": ["q"]}, f)
    report.ensure_unseen({"heldout_csv_sha256": "h", "train_csv_sha256": "t"}, f)  # old meta without the key


def test_main_v4_end_to_end_prints_the_preset_and_size(tmp_path, capsys):
    train, held, extra_dirs = _files(tmp_path)
    out = tmp_path / "models"
    code = train_model.main(["--version-columns", "no", "--preset", "v4", "--train", str(train),
                             "--heldout", str(held), "--extra-dirs", *[str(d) for d in extra_dirs],
                             "--out", str(out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert "preset: v4" in printed
    assert "n_estimators: 300  max_samples: 200" in printed
    assert "extra files: 2" in printed
    assert "model file:" in printed and "MB" in printed
    assert iso.load_model(out).log1p_columns == iso.LOG1P_COLUMNS


def test_main_reports_a_missing_extra_file_and_refuses_extras_for_the_baseline(tmp_path, capsys):
    train, held, extra_dirs = _files(tmp_path)
    args = ["--version-columns", "no", "--train", str(train), "--heldout", str(held), "--out", str(tmp_path / "o")]
    assert train_model.main(args + ["--preset", "v4", "--extra-dirs", str(tmp_path / "nope")]) == 1
    assert "Missing file" in capsys.readouterr().out
    assert train_model.main(args + ["--preset", "baseline", "--extra-dirs", str(extra_dirs[0])]) == 1
    assert "need --preset v4" in capsys.readouterr().out
    assert not (tmp_path / "o").exists()
