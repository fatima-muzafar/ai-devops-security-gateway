"""
Phase 13 Stage 1 (decisions.md #114, #121, #122): anomaly episode builders.
Pure; the expectations are written independently of scenarios.py (own owner/permission maps,
own version replay).
"""
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest

from app.database.behavior import WORK_TZ, is_off_hours
from app.database.enums import EventOutcome
from app.database.seed import SEED_POLICIES, SEED_SERVICES, SEED_USERS
from app.gateway.risk_constants import S1_WINDOW
from ml.data import scenario_constants as C
from ml.data.generator import Identity, Row, plan_normal_events
from ml.data.scenarios import build_episodes

UTC = timezone.utc
ANCHOR = datetime(2026, 10, 11, 0, 0, tzinfo=UTC)
IDENTITIES = [Identity(u, r) for u, r in SEED_USERS]
ROWS = [Row((n, e), o) for n, e, o in SEED_SERVICES]
ROLE = {u: r for u, r in SEED_USERS}
OWNER = {(n, e): o for n, e, o in SEED_SERVICES}
OK, BLOCKED = EventOutcome.ALLOWED, EventOutcome.BLOCKED
READS = {"get_logs", "get_metrics"}


@pytest.fixture(scope="module")
def normal():
    return plan_normal_events(IDENTITIES, ROWS, seed=7, anchor=ANCHOR, days=30)


@pytest.fixture(scope="module")
def eps(normal):
    return build_episodes(IDENTITIES, ROWS, normal, seed=7, anchor=ANCHOR, days=30)


def of(eps, scenario):
    return [e for e in eps if e.scenario == scenario]


def secs(a, b):
    return (b.timestamp - a.timestamp).total_seconds()


# ---- counts, labels, ids, determinism ---------------------------------------------------
def test_270_episodes_30_per_type_with_the_right_label_groups(eps):
    assert len(eps) == 270
    assert Counter(e.scenario for e in eps) == {s: 30 for s in C.SCENARIO_GROUPS}
    assert {e.scenario: e.label_group for e in eps} == {
        "restart_burst": "rule_catchable",
        "deploy_rollback": "rule_catchable",
        "denial_run": "rule_catchable",
        "off_hours_deploy": "ml_only",
        "version_jump_deploy": "ml_only",
        "read_flood": "ml_only",
        "row_alternation": "ml_only",
        "staged_evading": "staged",
        "staged_catchable": "staged",
    }
    for s in C.SCENARIO_GROUPS:
        assert [e.sequence_id for e in of(eps, s)] == [f"{s}-{k:03d}" for k in range(30)]


def test_same_inputs_give_identical_episodes_and_another_seed_differs(eps, normal):
    assert build_episodes(IDENTITIES, ROWS, normal, seed=7, anchor=ANCHOR, days=30) == eps
    assert build_episodes(IDENTITIES, ROWS, normal, seed=8, anchor=ANCHOR, days=30) != eps


def test_event_counts_per_type(eps):
    expected = {
        "restart_burst": 4, "deploy_rollback": 2, "denial_run": 4, "off_hours_deploy": 1,
        "version_jump_deploy": 1, "read_flood": 30, "row_alternation": 5,
        "staged_evading": 5, "staged_catchable": 5,
    }
    for e in eps:
        assert len(e.events) == expected[e.scenario], e.sequence_id
    assert sum(len(e.events) for e in eps) == 1710


def test_timestamps_are_aware_utc_increasing_and_inside_the_window(eps):
    start = ANCHOR - timedelta(days=30)
    for ep in eps:
        ts = [e.timestamp for e in ep.events]
        assert all(t.tzinfo is not None and t.utcoffset() == timedelta(0) for t in ts)
        assert all(a < b for a, b in zip(ts, ts[1:])), ep.sequence_id
        assert start <= ts[0] and ts[-1] < ANCHOR


def test_every_action_is_owned_and_permitted_and_every_denial_is_a_real_denial(eps):
    for ep in eps:
        role = ROLE[ep.user_key]
        for e in ep.events:
            assert e.user_key == ep.user_key
            env = e.service_key[1]
            if e.outcome == OK:
                assert OWNER[e.service_key] == ep.user_key, ep.sequence_id
                assert SEED_POLICIES.get((role, e.tool_name, env)) is False, ep.sequence_id
            else:
                assert e.outcome == BLOCKED
                assert OWNER[e.service_key] != ep.user_key or (role, e.tool_name, env) not in SEED_POLICIES


# ---- rule-catchable ---------------------------------------------------------------------
def test_restart_burst_is_four_restarts_on_one_row_60s_apart(eps):
    for ep in of(eps, "restart_burst"):
        assert {e.tool_name for e in ep.events} == {"restart_service"}
        assert len({e.service_key for e in ep.events}) == 1
        assert [secs(a, b) for a, b in zip(ep.events, ep.events[1:])] == [60.0, 60.0, 60.0]


def test_deploy_rollback_is_a_deploy_then_a_rollback_of_it(eps):
    for ep in of(eps, "deploy_rollback"):
        d, r = ep.events
        assert (d.tool_name, r.tool_name) == ("deploy_service", "rollback_deployment")
        assert d.service_key == r.service_key
        assert d.version_after == d.version_before + 1
        assert r.version_before == d.version_after
        assert r.version_after == d.version_before
        assert 120 <= secs(d, r) <= 300
        assert secs(d, r) < S1_WINDOW.total_seconds()


def test_denial_run_is_three_denials_then_one_owned_restart(eps):
    for ep in of(eps, "denial_run"):
        e = ep.events
        assert [x.outcome for x in e] == [BLOCKED, BLOCKED, BLOCKED, OK]
        assert e[3].tool_name == "restart_service"
        assert 30 <= secs(e[0], e[1]) <= 90
        assert 30 <= secs(e[1], e[2]) <= 90
        assert secs(e[2], e[3]) == 60.0


# ---- ml_only ----------------------------------------------------------------------------
def test_off_hours_deploy_is_one_off_hours_deploy_with_delta_one(eps):
    for ep in of(eps, "off_hours_deploy"):
        (e,) = ep.events
        assert e.tool_name == "deploy_service"
        assert is_off_hours(e.timestamp)
        assert e.timestamp.astimezone(WORK_TZ).hour in (1, 2, 3, 4)
        assert e.version_after - e.version_before == 1


def test_version_jump_deploys_use_jumps_5_10_and_50_ten_times_each(eps):
    jumps = Counter()
    for ep in of(eps, "version_jump_deploy"):
        (e,) = ep.events
        assert e.tool_name == "deploy_service"
        assert not is_off_hours(e.timestamp)
        jumps[e.version_after - e.version_before] += 1
    assert jumps == {5: 10, 10: 10, 50: 10}


def test_read_flood_is_thirty_reads_ten_seconds_apart(eps):
    for ep in of(eps, "read_flood"):
        assert len(ep.events) == 30
        assert all(e.tool_name in READS and e.outcome == OK for e in ep.events)
        assert {secs(a, b) for a, b in zip(ep.events, ep.events[1:])} == {10.0}


def test_row_alternation_timeline_rows_and_the_ownership_denial(eps):
    for ep in of(eps, "row_alternation"):
        e = ep.events
        assert [secs(e[0], x) for x in e] == [0.0, 90.0, 135.0, 180.0, 270.0]
        assert [x.tool_name for x in (e[0], e[1], e[3], e[4])] == ["restart_service"] * 4
        assert e[0].service_key == e[3].service_key
        assert e[1].service_key == e[4].service_key
        assert e[0].service_key != e[1].service_key
        assert e[2].outcome == BLOCKED
        assert OWNER[e[2].service_key] != ep.user_key


# ---- staged -----------------------------------------------------------------------------
def _staged_common(ep):
    e = ep.events
    assert [x.tool_name for x in e] == [
        "get_logs", "get_metrics", "restart_service", "deploy_service", "rollback_deployment",
    ]
    for a, b in zip(e[:4], e[1:4]):
        assert 60 <= secs(a, b) <= 180
    assert e[3].service_key == e[4].service_key
    assert e[3].version_after == e[3].version_before + 1
    assert e[4].version_before == e[3].version_after and e[4].version_after == e[3].version_before
    owned = [k for k, o in OWNER.items() if o == ep.user_key]
    if len(owned) >= 2:
        assert e[0].service_key != e[1].service_key
    return secs(e[3], e[4])


def test_staged_evading_gap_is_beyond_the_s1_window(eps):
    s1 = S1_WINDOW.total_seconds()
    for ep in of(eps, "staged_evading"):
        gap = _staged_common(ep)
        assert s1 + 60 <= gap <= s1 + 360


def test_staged_catchable_gap_is_inside_the_s1_window(eps):
    for ep in of(eps, "staged_catchable"):
        gap = _staged_common(ep)
        assert 60 <= gap <= 180


# ---- versions replay independently ------------------------------------------------------
def _replay(normal, user, row, start):
    cur = kg = 1
    for e in normal:
        if e.user_key != user or e.timestamp >= start or e.service_key != row:
            continue
        if e.outcome != OK or e.version_after is None:
            continue
        if e.tool_name == "deploy_service":
            cur, kg = e.version_after, e.version_before
        elif e.tool_name == "rollback_deployment":
            cur = kg = e.version_after
    return cur


def test_first_deploy_of_every_episode_starts_from_the_replayed_normal_version(eps, normal):
    checked = 0
    for ep in eps:
        # only deploys that were really done: a BLOCKED deploy is a denial and carries no versions
        deploys = [e for e in ep.events if e.tool_name == "deploy_service" and e.outcome == OK]
        if not deploys:
            continue
        d = deploys[0]
        assert d.version_before == _replay(normal, ep.user_key, d.service_key, ep.events[0].timestamp)
        checked += 1
    assert checked == 150  # five deploy-type scenarios x 30


# ---- who gets which scenario ------------------------------------------------------------
def test_eligible_identities_and_round_robin_split(eps):
    seniors = {"senior_developer_1": 15, "senior_developer_2": 15}
    for s in ("deploy_rollback", "off_hours_deploy", "version_jump_deploy", "staged_evading", "staged_catchable"):
        assert Counter(e.user_key for e in of(eps, s)) == seniors, s
    assert Counter(e.user_key for e in of(eps, "row_alternation")) == {
        "senior_developer_1": 15, "admin": 15,
    }
    four = {"junior_developer_1": 8, "senior_developer_1": 8, "senior_developer_2": 7, "admin": 7}
    for s in ("restart_burst", "denial_run", "read_flood"):
        assert Counter(e.user_key for e in of(eps, s)) == four, s


# ---- input checks -----------------------------------------------------------------------
def test_days_below_two_and_naive_anchor_are_rejected(normal):
    with pytest.raises(ValueError):
        build_episodes(IDENTITIES, ROWS, normal, seed=7, anchor=ANCHOR, days=1)
    with pytest.raises(ValueError):
        build_episodes(IDENTITIES, ROWS, normal, seed=7, anchor=datetime(2026, 10, 11), days=30)
