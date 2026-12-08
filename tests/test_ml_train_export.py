"""
Phase 13 Stage 2 (decisions.md #118, #123): the DB training export.
Throwaway users and services (qa_gen_*); events go in through add_behavior_event from
plan_normal_events. The real synthetic set is never touched (#71). The key test is PARITY: the
export from the DB must equal the in-memory features of the SAME plan.
"""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import or_

from app.database.behavior import add_behavior_event
from app.database.enums import Environment, EventOutcome, EventSource, Role
from app.database.models import BehaviorEvent, Service, Tool
from ml.data import train_export as te
from ml.data.dataset_builder import CSV_COLUMNS, MANIFEST_FILE, _row, to_feature_event
from ml.data.generator import Identity, Row, plan_normal_events
from ml.features.window_features import features_for_all
from qa_cleanup import delete_behavior_events

UTC = timezone.utc
ANCHOR = datetime(2026, 10, 11, 0, 0, tzinfo=UTC)
STG, PROD = Environment.STAGING, Environment.PRODUCTION
USERS = ["qa_gen_senior", "qa_gen_junior"]
KEYS = {
    ("qa-gen-a", STG): "a_stg",
    ("qa-gen-a", PROD): "a_prod",
    ("qa-gen-b", STG): "b_stg",
}


@pytest.fixture
def world(db, make_user, ag001_agent):
    """senior owns qa-gen-a staging+production; junior owns qa-gen-b staging; `other` owns
    qa-gen-c staging and is NOT exported. Depends on make_user, so it tears down first."""
    senior = make_user("qa_gen_senior", Role.SENIOR_DEVELOPER)
    junior = make_user("qa_gen_junior", Role.JUNIOR_DEVELOPER)
    other = make_user("qa_gen_other", Role.SENIOR_DEVELOPER)
    svc = {}
    for key, name, env, owner in [
        ("a_stg", "qa-gen-a", STG, senior),
        ("a_prod", "qa-gen-a", PROD, senior),
        ("b_stg", "qa-gen-b", STG, junior),
        ("c_stg", "qa-gen-c", STG, other),
    ]:
        s = Service(service_name=name, environment=env, current_version=1, known_good_version=1,
                    owner_id=owner.id, status="healthy")
        db.add(s)
        svc[key] = s
    db.commit()
    w = {
        "senior": senior, "junior": junior, "other": other, "svc": svc,
        "tools": {t.tool_name: t for t in db.query(Tool).all()},
        "agent": ag001_agent,
    }
    user_ids = [senior.id, junior.id, other.id]
    service_ids = [s.id for s in svc.values()]
    yield w
    db.rollback()
    delete_behavior_events(
        db, or_(BehaviorEvent.identity_id.in_(user_ids), BehaviorEvent.service_id.in_(service_ids))
    )
    db.query(Service).filter(Service.id.in_(service_ids)).delete(synchronize_session=False)
    db.commit()


def _plan():
    identities = [
        Identity("qa_gen_senior", Role.SENIOR_DEVELOPER),
        Identity("qa_gen_junior", Role.JUNIOR_DEVELOPER),
    ]
    rows = [
        Row(("qa-gen-a", STG), "qa_gen_senior"),
        Row(("qa-gen-a", PROD), "qa_gen_senior"),
        Row(("qa-gen-b", STG), "qa_gen_junior"),
    ]
    return plan_normal_events(identities, rows, seed=7, anchor=ANCHOR, days=7)


def _insert(db, w, plan, source=EventSource.SYNTHETIC):
    users = {"qa_gen_senior": w["senior"], "qa_gen_junior": w["junior"]}
    for ev in plan:
        add_behavior_event(
            db,
            identity_id=users[ev.user_key].id,
            agent_id=w["agent"].id,
            service=w["svc"][KEYS[ev.service_key]],
            tool=w["tools"][ev.tool_name],
            outcome=ev.outcome,
            timestamp=ev.timestamp,
            version_before=ev.version_before,
            version_after=ev.version_after,
            source=source,
        )
    db.flush()


def _by_user(rows):
    out = defaultdict(list)
    for r in rows:
        out[r["user_key"]].append(r)
    return dict(out)


def _expected_rows(plan):
    feats = features_for_all([to_feature_event(e) for e in plan])
    return [_row("", "normal", "normal", "", e, f) for e, f in zip(plan, feats)]


# ---- parity -----------------------------------------------------------------------------
def test_db_export_equals_the_in_memory_features_of_the_same_plan(db, world):
    plan = _plan()
    assert len(plan) > 100
    _insert(db, world, plan)
    db.commit()
    got = te.build_train_rows(te.load_training_events(db, USERS))
    assert len(got) == len(plan)
    assert _by_user(got) == _by_user(_expected_rows(plan))


def test_only_synthetic_rows_of_the_requested_users_are_read(db, world):
    plan = _plan()
    _insert(db, world, plan)
    t = ANCHOR - timedelta(days=1)
    add_behavior_event(  # a LIVE row of a requested user: must be ignored (#118)
        db, identity_id=world["senior"].id, agent_id=world["agent"].id, service=world["svc"]["a_stg"],
        tool=world["tools"]["get_logs"], outcome=EventOutcome.ALLOWED, timestamp=t, source=EventSource.LIVE,
    )
    add_behavior_event(  # a synthetic row of a user NOT requested: must be ignored
        db, identity_id=world["other"].id, agent_id=world["agent"].id, service=world["svc"]["c_stg"],
        tool=world["tools"]["get_logs"], outcome=EventOutcome.ALLOWED, timestamp=t, source=EventSource.SYNTHETIC,
    )
    db.commit()
    events = te.load_training_events(db, USERS)
    assert len(events) == len(plan)
    assert {e.user_key for e in events} == set(USERS)


# ---- errors -----------------------------------------------------------------------------
def test_unknown_username_fails_clearly(db, world):
    with pytest.raises(ValueError, match="Unknown usernames"):
        te.load_training_events(db, ["qa_gen_senior", "no_such_user"])


def test_zero_rows_fail_clearly(db, world, tmp_path):
    with pytest.raises(RuntimeError, match="No synthetic"):
        te.export_train(db, tmp_path, usernames=["qa_gen_senior"])
    assert not (tmp_path / te.TRAIN_FILE).exists()


# ---- read only --------------------------------------------------------------------------
def test_export_writes_nothing_to_the_database(db, world, tmp_path):
    _insert(db, world, _plan())
    db.commit()
    before = db.query(BehaviorEvent).count()
    te.export_train(db, tmp_path, usernames=USERS)
    assert db.query(BehaviorEvent).count() == before
    assert not db.new and not db.dirty and not db.deleted


# ---- files and manifest -----------------------------------------------------------------
def test_export_writes_csv_and_a_new_manifest(db, world, tmp_path):
    plan = _plan()
    _insert(db, world, plan)
    db.commit()
    manifest = te.export_train(db, tmp_path, usernames=USERS)

    with open(tmp_path / te.TRAIN_FILE, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == list(CSV_COLUMNS)
        rows = list(reader)
    assert len(rows) == len(plan)
    assert all(r["label_group"] == "normal" and r["sequence_id"] == "" and r["step_index"] == "" for r in rows)

    stamps = [e.timestamp for e in plan]
    assert manifest["train"] == {
        "rows": len(plan),
        "per_identity": dict(sorted(Counter(e.user_key for e in plan).items())),
        "outcomes": dict(sorted(Counter(e.outcome.value for e in plan).items())),
        "usernames": sorted(USERS),
        "first_timestamp": min(stamps).isoformat(),
        "last_timestamp": max(stamps).isoformat(),
    }
    assert manifest["files_sha256"] == {
        te.TRAIN_FILE: hashlib.sha256((tmp_path / te.TRAIN_FILE).read_bytes()).hexdigest()
    }
    assert isinstance(manifest["git_commit"], str) and manifest["git_commit"]
    assert json.loads((tmp_path / MANIFEST_FILE).read_text(encoding="utf-8")) == manifest


def test_export_merges_into_an_existing_stage1_manifest(db, world, tmp_path):
    _insert(db, world, _plan())
    db.commit()
    existing = {
        "seed": 43,
        "rows": {"heldout_normal": 5, "anomalies": 7},
        "files_sha256": {"heldout_normal_features.csv": "abc"},
    }
    (tmp_path / MANIFEST_FILE).write_text(json.dumps(existing), encoding="utf-8")
    manifest = te.export_train(db, tmp_path, usernames=USERS)
    assert manifest["seed"] == 43
    assert manifest["rows"] == {"heldout_normal": 5, "anomalies": 7}
    assert manifest["files_sha256"]["heldout_normal_features.csv"] == "abc"
    assert te.TRAIN_FILE in manifest["files_sha256"]
    assert manifest["train"]["rows"] > 100
    assert "git_commit" not in manifest  # only a NEW manifest gets one


def test_same_rows_give_the_same_hash(db, world, tmp_path):
    _insert(db, world, _plan())
    db.commit()
    a = te.export_train(db, tmp_path / "a", usernames=USERS)
    b = te.export_train(db, tmp_path / "b", usernames=USERS)
    assert a["files_sha256"] == b["files_sha256"]


# ---- CLI --------------------------------------------------------------------------------
def test_parse_args_default_out_and_no_session_at_import():
    from ml.data.dataset_builder import DEFAULT_OUT

    assert te.parse_args([]).out == DEFAULT_OUT
    assert str(te.parse_args(["--out", "x"]).out) == "x"
    assert te.DEFAULT_USERS == ["junior_developer_1", "senior_developer_1", "senior_developer_2", "admin"]
    assert not hasattr(te, "SessionLocal")
