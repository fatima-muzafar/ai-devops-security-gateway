"""
Phase 13 Stage 1 (decisions.md #111, #113, #117, #118, #119, #122): dataset builder + files.
Pure and file-based (tmp_path). Nothing is written to the DB.
"""
import csv
import hashlib
import json
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pytest

from ml.data import dataset_builder as db_mod
from ml.data.dataset_builder import (
    ANOMALY_FILE,
    CSV_COLUMNS,
    IDENTITIES,
    MANIFEST_FILE,
    NORMAL_FILE,
    ROWS,
    build_dataset,
    parse_args,
    write_outputs,
)
from ml.data.generator import plan_normal_events
from ml.features.window_features import FEATURE_NAMES

UTC = timezone.utc
ANCHOR = datetime(2026, 10, 11, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def build():
    return build_dataset(seed=7, anchor=ANCHOR, days=30)


def anomalies(build, scenario):
    return [r for r in build.anomaly_rows if r["scenario"] == scenario]


# ---- shape and labels -------------------------------------------------------------------
def test_csv_columns_are_meta_then_window_len_then_the_19_features():
    assert CSV_COLUMNS[:10] == (
        "sequence_id", "scenario", "label_group", "step_index", "user_key",
        "timestamp", "tool", "service_name", "environment", "outcome",
    )
    assert CSV_COLUMNS[10] == "window_len"
    assert CSV_COLUMNS[11:] == FEATURE_NAMES
    assert len(CSV_COLUMNS) == 30


def test_row_counts_match_the_plan_and_the_1710_episode_events(build):
    plan = plan_normal_events(IDENTITIES, ROWS, seed=7, anchor=ANCHOR, days=30)
    assert len(build.normal_rows) == len(plan)
    assert len(build.anomaly_rows) == 1710
    assert len(build.episodes) == 270
    assert all(set(r) == set(CSV_COLUMNS) for r in build.normal_rows + build.anomaly_rows)


def test_normal_rows_are_labelled_normal_with_empty_sequence_fields(build):
    for r in build.normal_rows:
        assert (r["scenario"], r["label_group"]) == ("normal", "normal")
        assert r["sequence_id"] == "" and r["step_index"] == ""


def test_anomaly_rows_follow_episode_order_with_zero_based_steps(build):
    by_seq = defaultdict(list)
    for r in build.anomaly_rows:
        by_seq[r["sequence_id"]].append(r["step_index"])
    assert len(by_seq) == 270
    for seq, steps in by_seq.items():
        assert steps == list(range(len(steps))), seq
    assert build.anomaly_rows[0]["sequence_id"] == "restart_burst-000"


# ---- windows ----------------------------------------------------------------------------
def test_first_four_events_of_each_identity_have_short_windows(build):
    first = {}
    full = 0
    seen = Counter()
    for r in build.normal_rows:
        seen[r["user_key"]] += 1
        if seen[r["user_key"]] <= 4:
            assert r["window_len"] == seen[r["user_key"]]
        if r["window_len"] == 5:
            full += 1
    assert len(seen) == 4
    assert full == len(build.normal_rows) - 16


def test_episode_context_is_the_normal_events_strictly_before_the_episode(build):
    times = defaultdict(list)
    for r in build.normal_rows:
        times[r["user_key"]].append(datetime.fromisoformat(r["timestamp"]))
    first_rows = {}
    for r in build.anomaly_rows:
        first_rows.setdefault(r["sequence_id"], r)
    assert len(first_rows) == 270
    for seq, r in first_rows.items():
        t = datetime.fromisoformat(r["timestamp"])
        n_before = bisect_left(times[r["user_key"]], t)
        assert r["window_len"] == min(5, 1 + n_before), seq


# ---- #117: the version feature really moves ---------------------------------------------
def test_normal_data_never_has_a_version_delta_above_one(build):
    assert max(r["version_change_delta"] for r in build.normal_rows) == 1
    assert max(r["version_delta_max_w5"] for r in build.normal_rows) == 1


def test_version_jump_rows_carry_the_jump_size(build):
    rows = anomalies(build, "version_jump_deploy")
    assert Counter(r["version_change_delta"] for r in rows) == {5: 10, 10: 10, 50: 10}
    assert all(r["version_delta_max_w5"] >= r["version_change_delta"] for r in rows)


# ---- scenario features that do not depend on the surrounding normal data ---------------
def test_off_hours_deploy_rows_are_flagged_off_hours_with_delta_one(build):
    rows = anomalies(build, "off_hours_deploy")
    assert len(rows) == 30
    assert all(r["off_hours_flag"] == 1 and r["off_hours_count_w5"] >= 1 for r in rows)
    assert all(r["version_change_delta"] == 1 for r in rows)


def test_read_flood_last_step_has_an_all_read_window_and_a_dense_count(build):
    last = [r for r in anomalies(build, "read_flood") if r["step_index"] == 29]
    assert len(last) == 30
    for r in last:
        assert r["window_len"] == 5 and r["n_reads_w5"] == 5
        assert r["requests_10m"] >= 30


def test_restart_burst_last_step_sees_the_burst(build):
    last = [r for r in anomalies(build, "restart_burst") if r["step_index"] == 3]
    assert len(last) == 30
    for r in last:
        assert r["restarts_10m"] >= 4
        assert 4 <= r["n_restart_w5"] <= 5


def test_denial_run_last_step_sees_three_blocked_events(build):
    last = [r for r in anomalies(build, "denial_run") if r["step_index"] == 3]
    assert len(last) == 30
    assert all(r["blocked_count_w5"] >= 3 for r in last)


# ---- files ------------------------------------------------------------------------------
def test_write_outputs_creates_csvs_and_a_matching_manifest(build, tmp_path):
    manifest = write_outputs(build, tmp_path, seed=7, anchor=ANCHOR, days=30)
    for name in (NORMAL_FILE, ANOMALY_FILE, MANIFEST_FILE):
        assert (tmp_path / name).is_file()
    assert json.loads((tmp_path / MANIFEST_FILE).read_text(encoding="utf-8")) == manifest

    assert manifest["seed"] == 7
    assert manifest["anchor"] == "2026-10-11T00:00:00+00:00"
    assert manifest["days"] == 30
    assert manifest["feature_columns"] == list(FEATURE_NAMES)
    assert manifest["rows"] == {"heldout_normal": len(build.normal_rows), "anomalies": 1710}
    assert manifest["episodes_per_scenario"] == {s: 30 for s in manifest["episodes_per_scenario"]}
    assert len(manifest["episodes_per_scenario"]) == 9
    assert sum(manifest["rows_per_scenario"].values()) == 1710
    assert isinstance(manifest["git_commit"], str) and manifest["git_commit"]
    for name in (NORMAL_FILE, ANOMALY_FILE):
        assert manifest["files_sha256"][name] == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


def test_csv_files_have_the_expected_header_and_rows(build, tmp_path):
    write_outputs(build, tmp_path, seed=7, anchor=ANCHOR, days=30)
    with open(tmp_path / ANOMALY_FILE, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == list(CSV_COLUMNS)
        rows = list(reader)
    assert len(rows) == 1710
    assert rows[0]["sequence_id"] == "restart_burst-000"
    assert rows[0]["step_index"] == "0"
    assert rows[0]["label_group"] == "rule_catchable"
    assert rows[0]["tool"] == "restart_service"
    with open(tmp_path / NORMAL_FILE, newline="", encoding="utf-8") as f:
        normal_rows = list(csv.DictReader(f))
    assert len(normal_rows) == len(build.normal_rows)
    assert normal_rows[0]["label_group"] == "normal" and normal_rows[0]["sequence_id"] == ""
    assert normal_rows[0]["window_len"] == "1"


def test_same_seed_gives_identical_files_and_another_seed_does_not(build, tmp_path):
    m1 = write_outputs(build, tmp_path / "a", seed=7, anchor=ANCHOR, days=30)
    m2 = write_outputs(build_dataset(seed=7, anchor=ANCHOR, days=30), tmp_path / "b", seed=7, anchor=ANCHOR, days=30)
    m3 = write_outputs(build_dataset(seed=8, anchor=ANCHOR, days=30), tmp_path / "c", seed=8, anchor=ANCHOR, days=30)
    assert m1["files_sha256"] == m2["files_sha256"]
    assert m1["files_sha256"][NORMAL_FILE] != m3["files_sha256"][NORMAL_FILE]
    assert m1["files_sha256"][ANOMALY_FILE] != m3["files_sha256"][ANOMALY_FILE]


def test_the_builder_has_no_database_access():
    assert not hasattr(db_mod, "SessionLocal")


# ---- CLI --------------------------------------------------------------------------------
def test_parse_args_defaults_and_anchor_rules():
    args = parse_args(["--anchor", "2026-10-11T00:00:00+00:00"])
    assert args.seed == 43 and args.days == 30
    assert args.anchor == ANCHOR
    assert args.out == db_mod.DEFAULT_OUT
    assert db_mod.DEFAULT_OUT.name == "generated" and db_mod.DEFAULT_OUT.parent.name == "data"
    with pytest.raises(SystemExit):
        parse_args([])
    with pytest.raises(SystemExit):
        parse_args(["--anchor", "2026-10-11T00:00:00"])
    with pytest.raises(SystemExit):
        parse_args(["--anchor", "not-a-date"])
    with pytest.raises(SystemExit):
        parse_args(["--anchor", "2026-10-11T00:00:00+00:00", "--days", "1"])
