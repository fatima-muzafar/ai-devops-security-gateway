"""
Phase 14 Stage 2 (decisions.md #130, #134): metrics, report and PNG graphs.
File-based (tmp_path); nothing touches the DB. Expected values are worked out by hand.
In the hand-built case the scorer is patched so that score = the first feature column (requests_10m).
"""
import csv
import json
from types import SimpleNamespace

import numpy as np
import pytest

from ml.data.dataset_builder import ANOMALY_FILE, CSV_COLUMNS, NORMAL_FILE
from ml.evaluation import phase14_report as report
from ml.evaluation import plots
from ml.features.window_features import FEATURE_NAMES
from ml.training import isolation_forest as iso
from ml.training import train_model

PNG = b"\x89PNG\r\n\x1a\n"


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _row(score, *, window_len=5, scenario="normal", label_group="normal", sequence_id=""):
    row = {c: "" for c in CSV_COLUMNS}
    for name in FEATURE_NAMES:
        row[name] = 0
    row.update(requests_10m=score, window_len=window_len, scenario=scenario,
               label_group=label_group, sequence_id=sequence_id)
    return row


def _episode(scenario, group, k, scores, window_len=5):
    return [_row(s, window_len=window_len, scenario=scenario, label_group=group,
                 sequence_id=f"{scenario}-{k:03d}") for s in scores]


@pytest.fixture
def stub_loaded(monkeypatch):
    monkeypatch.setattr(report, "anomaly_scores", lambda model, X: X[:, 0])
    return SimpleNamespace(model=None, columns=iso.training_columns(False), thresholds=iso.Thresholds(10.0, 20.0))


def _hand_built():
    normals = [_row(v) for v in (1, 2, 3, 4, 5, 6, 7, 8, 15, 25)] + [_row(99, window_len=3) for _ in range(2)]
    anomalies = (
        _episode("read_flood", "ml_only", 0, [1, 12, 30])
        + _episode("read_flood", "ml_only", 1, [2, 3, 4])
        + _episode("version_jump_deploy", "ml_only", 0, [5])
        + _episode("staged_evading", "staged", 0, [50, 1])
        + _episode("staged_evading", "staged", 1, [99], window_len=3)
        + _episode("restart_burst", "rule_catchable", 0, [40, 40])
    )
    return normals, anomalies


# ---------- metric arithmetic ----------

def test_compute_metrics_exact_values():
    m = report.compute_metrics(tp=30, fp=10, tn=50, fn=10)
    assert m["accuracy"] == pytest.approx(80 / 100)
    assert m["precision"] == pytest.approx(30 / 40)
    assert m["recall"] == pytest.approx(30 / 40)
    assert m["f1"] == pytest.approx(0.75)
    assert m["fpr"] == pytest.approx(10 / 60)


def test_compute_metrics_zero_denominators_give_zero():
    m = report.compute_metrics(tp=0, fp=0, tn=5, fn=5)
    assert m == {"accuracy": 0.5, "precision": 0.0, "recall": 0.0, "f1": 0.0, "fpr": 0.0}
    assert report.compute_metrics(0, 0, 0, 0)["accuracy"] == 0.0


# ---------- the hand-built case ----------

def test_ml_relevant_view_counts_and_metrics(stub_loaded):
    normals, anomalies = _hand_built()
    result = report.evaluate(stub_loaded, normals, anomalies)
    v = result["views"]["ml_relevant"]
    assert v["positive_groups"] == ["ml_only", "staged"]
    assert (v["n_positives"], v["n_negatives"]) == (10, 12)
    assert v["counts"] == {"tp": 3, "fp": 2, "tn": 10, "fn": 7}
    assert v["metrics"]["accuracy"] == pytest.approx(13 / 22)
    assert v["metrics"]["precision"] == pytest.approx(0.6)
    assert v["metrics"]["recall"] == pytest.approx(0.3)
    assert v["metrics"]["f1"] == pytest.approx(0.4)
    assert v["metrics"]["fpr"] == pytest.approx(2 / 12)
    assert result["accuracy_target"] == 0.75
    assert result["accuracy_target_met"] is False


def test_all_rows_view_adds_the_rule_catchable_rows(stub_loaded):
    normals, anomalies = _hand_built()
    v = report.evaluate(stub_loaded, normals, anomalies)["views"]["all_rows"]
    assert (v["n_positives"], v["n_negatives"]) == (12, 12)
    assert v["counts"] == {"tp": 5, "fp": 2, "tn": 10, "fn": 7}
    assert v["metrics"]["accuracy"] == pytest.approx(15 / 24)
    assert v["metrics"]["precision"] == pytest.approx(5 / 7)
    assert v["metrics"]["recall"] == pytest.approx(5 / 12)


def test_fpr_levels_and_abstained_counts(stub_loaded):
    normals, anomalies = _hand_built()
    result = report.evaluate(stub_loaded, normals, anomalies)
    assert result["thresholds"] == {"medium": 10.0, "high": 20.0}
    assert result["normal_levels"] == {"LOW": 10, "MEDIUM": 1, "HIGH": 1}  # 8 low + 2 abstained
    assert result["fpr"]["medium_plus"] == pytest.approx(2 / 12)
    assert result["fpr"]["high"] == pytest.approx(1 / 12)
    assert result["abstained"] == {"normal": 2, "anomaly": 1}
    assert result["n_normal_rows"] == 12
    assert result["n_anomaly_rows"] == 12
    assert len(result["scores"]["normal"]) == 10
    assert len(result["scores"]["ml_relevant_anomalies"]) == 9


def test_episode_detection_per_scenario_and_group(stub_loaded):
    normals, anomalies = _hand_built()
    ed = report.evaluate(stub_loaded, normals, anomalies)["episode_detection"]
    assert ed["per_scenario"]["read_flood"] == {
        "label_group": "ml_only", "episodes": 2, "episodes_detected": 1, "episode_rate": 0.5,
        "rows": 6, "rows_flagged": 2, "rows_abstained": 0,
    }
    assert ed["per_scenario"]["version_jump_deploy"] == {
        "label_group": "ml_only", "episodes": 1, "episodes_detected": 0, "episode_rate": 0.0,
        "rows": 1, "rows_flagged": 0, "rows_abstained": 0,
    }
    assert ed["per_scenario"]["staged_evading"] == {
        "label_group": "staged", "episodes": 2, "episodes_detected": 1, "episode_rate": 0.5,
        "rows": 3, "rows_flagged": 1, "rows_abstained": 1,
    }
    assert ed["per_scenario"]["restart_burst"] == {
        "label_group": "rule_catchable", "episodes": 1, "episodes_detected": 1, "episode_rate": 1.0,
        "rows": 2, "rows_flagged": 2, "rows_abstained": 0,
    }
    assert ed["per_label_group"] == {
        "ml_only": {"episodes": 3, "episodes_detected": 1, "episode_rate": pytest.approx(1 / 3)},
        "staged": {"episodes": 2, "episodes_detected": 1, "episode_rate": 0.5},
        "rule_catchable": {"episodes": 1, "episodes_detected": 1, "episode_rate": 1.0},
    }


def test_a_score_exactly_on_a_threshold_counts_as_that_level(stub_loaded):
    normals = [_row(9.99), _row(10.0), _row(20.0)]
    anomalies = _episode("read_flood", "ml_only", 0, [5])
    result = report.evaluate(stub_loaded, normals, anomalies)
    assert result["normal_levels"] == {"LOW": 1, "MEDIUM": 1, "HIGH": 1}


def test_format_report_shows_the_target_verdict_and_both_views(stub_loaded):
    normals, anomalies = _hand_built()
    text = report.format_report(report.evaluate(stub_loaded, normals, anomalies))
    assert "ML-relevant view (normal + ml_only + staged):" in text
    assert "accuracy target (> 75%): NOT MET" in text
    assert "All rows (adds rule_catchable, NOT ML evidence):" in text
    assert "TP 3 FP 2 TN 10 FN 7" in text
    assert "read_flood" in text and "1/2 = 0.500" in text


# ---------- unseen-data guard ----------

def test_ensure_unseen_refuses_the_calibration_and_training_files(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    digest = iso.sha256_file(f)
    with pytest.raises(ValueError, match="calibration"):
        report.ensure_unseen({"heldout_csv_sha256": digest, "train_csv_sha256": "z"}, f)
    with pytest.raises(ValueError, match="training"):
        report.ensure_unseen({"heldout_csv_sha256": "y", "train_csv_sha256": digest}, f)
    report.ensure_unseen({"heldout_csv_sha256": "y", "train_csv_sha256": "z"}, f)  # no error


# ---------- the PNG graphs ----------

def test_write_figures_makes_four_real_png_files(stub_loaded, tmp_path):
    normals, anomalies = _hand_built()
    result = report.evaluate(stub_loaded, normals, anomalies)
    paths = plots.write_figures(result, tmp_path / "figs")
    assert set(paths) == {"confusion_matrix", "metrics_comparison", "score_distribution", "scenario_detection"}
    assert {p.name for p in paths.values()} == {
        "confusion_matrix.png", "metrics_comparison.png", "score_distribution.png", "scenario_detection.png",
    }
    for p in paths.values():
        data = p.read_bytes()
        assert data.startswith(PNG)
        assert len(data) > 2000


# ---------- end to end on a tiny real model ----------

def _tiny_setup(tmp_path):
    rng = np.random.default_rng(21)

    def rows(n, lo, hi, **kw):
        out = []
        for _ in range(n):
            r = _row(0, **kw)
            for name in FEATURE_NAMES:
                r[name] = round(float(rng.uniform(lo, hi)), 6)
            out.append(r)
        return out

    train_csv, held_csv = tmp_path / "train.csv", tmp_path / "held.csv"
    _write_csv(train_csv, rows(120, 0, 5))
    _write_csv(held_csv, rows(60, 0, 5))
    models = tmp_path / "models"
    train_model.train_and_save(train_csv, held_csv, models, include_version=False)

    data = tmp_path / "seed44"
    data.mkdir()
    normal = rows(50, 0, 5) + rows(3, 0, 5, window_len=2)
    anomalies = (
        [dict(r, scenario="read_flood", label_group="ml_only", sequence_id="read_flood-000") for r in rows(4, 20, 30)]
        + [dict(r, scenario="staged_evading", label_group="staged", sequence_id="staged_evading-000") for r in rows(3, 20, 30)]
        + [dict(r, scenario="restart_burst", label_group="rule_catchable", sequence_id="restart_burst-000") for r in rows(2, 20, 30)]
    )
    _write_csv(data / NORMAL_FILE, normal)
    _write_csv(data / ANOMALY_FILE, anomalies)
    return data, models, held_csv


def test_main_end_to_end_writes_json_and_four_pngs(tmp_path, capsys):
    data, models, _ = _tiny_setup(tmp_path)
    out = tmp_path / "out"
    code = report.main(["--data-dir", str(data), "--models-dir", str(models), "--out", str(out)])
    assert code == 0
    printed = capsys.readouterr().out
    assert "ML-relevant view" in printed
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert "scores" not in metrics
    ml = metrics["views"]["ml_relevant"]["counts"]
    assert ml["tp"] + ml["fn"] == 7          # 4 ml_only + 3 staged
    assert ml["fp"] + ml["tn"] == 53         # all normal rows, short windows included
    assert metrics["views"]["all_rows"]["n_positives"] == 9
    assert metrics["abstained"] == {"normal": 3, "anomaly": 0}
    assert set(metrics["episode_detection"]["per_scenario"]) == {"read_flood", "staged_evading", "restart_burst"}
    assert metrics["inputs"]["model_sha256"] == iso.load_model(models).meta["model_sha256"]
    for name in plots.FILES.values():
        assert (out / name).read_bytes().startswith(PNG)


def test_main_refuses_when_the_normal_file_is_the_calibration_file(tmp_path, capsys):
    data, models, held_csv = _tiny_setup(tmp_path)
    (data / NORMAL_FILE).write_bytes(held_csv.read_bytes())
    out = tmp_path / "out"
    code = report.main(["--data-dir", str(data), "--models-dir", str(models), "--out", str(out)])
    assert code == 1
    assert "calibration file" in capsys.readouterr().out
    assert not (out / "metrics.json").exists()


def test_main_reports_a_missing_model_instead_of_crashing(tmp_path, capsys):
    code = report.main(["--data-dir", str(tmp_path), "--models-dir", str(tmp_path / "none")])
    assert code == 1
    assert "Cannot run the evaluation" in capsys.readouterr().out
