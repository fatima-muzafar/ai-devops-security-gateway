"""
Phase 13 Stage 1 (decisions.md #112, #120, #122): the pure feature function.
Hand-built events, exact expected values. No DB used by the tests themselves.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.database.enums import Environment, EventOutcome
from ml.features.window_features import (
    FEATURE_NAMES,
    VERSION_FEATURES,
    FeatureEvent,
    compute_features,
    feature_columns,
    features_for_all,
)

UTC = timezone.utc
T0 = datetime(2026, 10, 10, 5, 0, tzinfo=UTC)
A = ("auth-service", Environment.STAGING)
B = ("payment-service", Environment.PRODUCTION)
OK, BLOCKED, FAILED, PENDING = (
    EventOutcome.ALLOWED,
    EventOutcome.BLOCKED,
    EventOutcome.FAILED,
    EventOutcome.PENDING,
)


def ev(sec, tool="get_logs", row=A, outcome=OK, off=False, vb=None, va=None, user="u1"):
    return FeatureEvent(user, row, tool, outcome, T0 + timedelta(seconds=sec), off, vb, va)


# ---- column helpers ---------------------------------------------------------------------
def test_feature_columns_default_is_all_19_in_order_without_window_len():
    cols = feature_columns()
    assert cols == list(FEATURE_NAMES)
    assert len(cols) == 19 and len(set(cols)) == 19
    assert "window_len" not in cols


def test_feature_columns_without_version_drops_exactly_the_two_version_columns():
    cols = feature_columns(include_version=False)
    assert VERSION_FEATURES == ("version_change_delta", "version_delta_max_w5")
    assert len(cols) == 17
    assert not set(cols) & set(VERSION_FEATURES)
    assert cols == [c for c in FEATURE_NAMES if c not in VERSION_FEATURES]


# ---- exact values -----------------------------------------------------------------------
def test_single_read_event_has_exact_baseline_values():
    assert compute_features([], ev(0)) == {
        "window_len": 1,
        "requests_10m": 1,
        "requests_60m": 1,
        "state_changes_60m": 0,
        "restarts_10m": 0,
        "production_share_w5": 0.0,
        "off_hours_flag": 0,
        "off_hours_count_w5": 0,
        "distinct_services_60m": 1,
        "blocked_count_w5": 0,
        "failed_count_w5": 0,
        "n_reads_w5": 1,
        "n_restart_w5": 0,
        "n_deploy_w5": 0,
        "n_rollback_w5": 0,
        "n_tool_switches_w5": 0,
        "n_service_switches_w5": 0,
        "mean_gap_seconds_w5": 0.0,
        "version_change_delta": 0,
        "version_delta_max_w5": 0,
    }


def test_window_uses_only_the_last_five_events_and_every_feature_is_exact():
    history = [
        ev(0, "get_logs", A),  # falls OUT of the window of the 6th event
        ev(60, "get_metrics", A, off=True),
        ev(120, "restart_service", A),
        ev(180, "deploy_service", A, vb=2, va=3),
        ev(240, "rollback_deployment", B, outcome=FAILED),
    ]
    cur = ev(300, "restart_service", B, outcome=BLOCKED)
    f = compute_features(history, cur)
    assert f["window_len"] == 5
    assert f["requests_10m"] == 6
    assert f["requests_60m"] == 6
    assert f["state_changes_60m"] == 4
    assert f["restarts_10m"] == 2
    assert f["production_share_w5"] == 0.4
    assert f["off_hours_flag"] == 0
    assert f["off_hours_count_w5"] == 1
    assert f["distinct_services_60m"] == 2
    assert f["blocked_count_w5"] == 1
    assert f["failed_count_w5"] == 1
    assert f["n_reads_w5"] == 1
    assert f["n_restart_w5"] == 2
    assert f["n_deploy_w5"] == 1
    assert f["n_rollback_w5"] == 1
    assert f["n_tool_switches_w5"] == 4
    assert f["n_service_switches_w5"] == 1
    assert f["mean_gap_seconds_w5"] == 60.0
    assert f["version_change_delta"] == 0
    assert f["version_delta_max_w5"] == 1


def test_rollback_delta_and_off_hours_flag_of_the_current_event():
    f = compute_features([], ev(0, "rollback_deployment", off=True, vb=5, va=2))
    assert f["version_change_delta"] == 3
    assert f["version_delta_max_w5"] == 3
    assert f["off_hours_flag"] == 1
    assert f["off_hours_count_w5"] == 1


def test_jump_deploy_delta_is_the_jump_size():
    f = compute_features([ev(0, "get_logs")], ev(30, "deploy_service", vb=3, va=53))
    assert f["version_change_delta"] == 50
    assert f["version_delta_max_w5"] == 50
    assert f["window_len"] == 2


# ---- rolling spans: exact boundaries ----------------------------------------------------
def test_ten_minute_span_excludes_an_event_exactly_ten_minutes_old():
    history = [ev(0, "get_logs"), ev(1, "restart_service")]
    f = compute_features(history, ev(600, "restart_service"))
    assert f["requests_10m"] == 2  # the t=0 event is exactly 600 s old: out; t=1 is 599 s: in
    assert f["requests_60m"] == 3
    assert f["restarts_10m"] == 2
    assert f["state_changes_60m"] == 2
    assert f["window_len"] == 3


def test_sixty_minute_span_excludes_an_event_exactly_sixty_minutes_old():
    assert compute_features([ev(0)], ev(3600))["requests_60m"] == 1
    assert compute_features([ev(0)], ev(3599))["requests_60m"] == 2


def test_pending_is_an_attempt_but_not_blocked_or_failed():
    f = compute_features([ev(0, "restart_service", outcome=PENDING)], ev(30, "get_logs"))
    assert f["requests_10m"] == 2
    assert f["state_changes_60m"] == 1
    assert f["n_restart_w5"] == 1
    assert f["blocked_count_w5"] == 0
    assert f["failed_count_w5"] == 0


def test_blocked_events_count_as_blocked_and_as_attempts():
    f = compute_features([ev(0, "deploy_service", outcome=BLOCKED)], ev(30, "restart_service"))
    assert f["blocked_count_w5"] == 1
    assert f["state_changes_60m"] == 2
    assert f["requests_10m"] == 2


# ---- validation -------------------------------------------------------------------------
def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError):
        FeatureEvent("u1", A, "get_logs", OK, datetime(2026, 10, 10, 5, 0), False)


def test_history_of_another_identity_is_rejected():
    with pytest.raises(ValueError):
        compute_features([ev(0, user="u2")], ev(10, user="u1"))


def test_history_newer_than_current_is_rejected():
    with pytest.raises(ValueError):
        compute_features([ev(100)], ev(10))


# ---- features_for_all -------------------------------------------------------------------
def test_features_for_all_is_aligned_and_keeps_identities_apart():
    events = [ev(0, user="u1"), ev(1, user="u2"), ev(2, user="u1")]
    out = features_for_all(events)
    assert [f["window_len"] for f in out] == [1, 1, 2]
    assert out[2]["requests_10m"] == 2
    assert out[1] == compute_features([], events[1])
    assert out[2] == compute_features([events[0]], events[2])


def test_features_for_all_rejects_an_identity_timeline_out_of_order():
    with pytest.raises(ValueError):
        features_for_all([ev(10, user="u1"), ev(5, user="u1")])
