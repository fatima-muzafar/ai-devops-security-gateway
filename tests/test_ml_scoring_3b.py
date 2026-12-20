"""
Phase 14 Stage 3b (decisions.md #148, #149, #150): the 24-hour window age limit and the ML_SCORING_ENABLED switch.
Same style as tests/test_ml_scoring.py (fake model, real behavior_events of throwaway users). Request ids: QA-ML3B-.
NOTE: if ML_SCORING_ENABLED is set to an off value in your shell or backend/.env, unset it before running pytest.
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database.behavior import add_behavior_event, is_off_hours
from app.database.enums import Environment, EventOutcome, EventSource, RiskLevel, Role
from app.database.models import BehaviorEvent, RiskAssessment, SecurityRequest, Service, ServiceStateHistory, Tool
from app.gateway import ml_scoring
from app.gateway.ml_scoring import MlAssessment, MlScorer, get_ml_scorer, ml_scoring_enabled
from app.main import app
from ml.features.window_features import FeatureEvent, compute_features
from ml.training import isolation_forest as iso
from qa_cleanup import delete_requests

PATH = "/api/gateway/tool-request"
USER, SVC = "qa_ml3b_admin", "qa-ml3b-svc"
STAGING = Environment.STAGING
LOW = RiskLevel.LOW
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
THRESHOLDS = iso.Thresholds(0.5, 0.7)
SHORT = MlAssessment(LOW, ("ml=short_window",))


class FakeModel:
    def __init__(self, score=0.3):
        self.score, self.calls, self.last_X = score, 0, None

    def score_samples(self, X):
        self.calls += 1
        self.last_X = np.array(X)
        return np.full(len(X), -self.score)


def scorer_for(model):
    loaded = iso.LoadedModel(model=model, meta={}, columns=iso.training_columns(False),
                             thresholds=THRESHOLDS, log1p_columns=())
    return MlScorer(loader=lambda d: loaded)


@pytest.fixture
def w(db, make_user, ag001_agent):
    admin = make_user(USER, Role.ADMIN)
    stg = Service(service_name=SVC, environment=STAGING, current_version=1, known_good_version=1,
                  owner_id=admin.id, status="healthy")
    db.add(stg)
    db.commit()
    sid, uid = stg.id, admin.id
    tools = {t.tool_name: t for t in db.query(Tool).all()}
    yield SimpleNamespace(db=db, admin=admin, stg=stg, tools=tools, agent=ag001_agent, uid=uid)
    db.rollback()
    db.query(BehaviorEvent).filter(BehaviorEvent.identity_id == uid).delete(synchronize_session=False)
    db.commit()
    delete_requests(db, SecurityRequest.service_id == sid)
    db.query(ServiceStateHistory).filter(ServiceStateHistory.service_id == sid).delete(synchronize_session=False)
    db.query(Service).filter(Service.id == sid).delete(synchronize_session=False)
    db.commit()


def add(w, tool, minutes_before, outcome=EventOutcome.ALLOWED):
    ts = NOW - timedelta(minutes=minutes_before)
    add_behavior_event(w.db, identity_id=w.uid, agent_id=w.agent.id, service=w.stg, tool=w.tools[tool],
                       outcome=outcome, timestamp=ts, source=EventSource.LIVE)
    return ts


def score(w, scorer, tool="get_logs"):
    return scorer.score(w.db, user_id=w.uid, tool_name=tool, service_name=SVC, environment=STAGING, now=NOW)


# --------------------------------------------------------------------------- #148: events older than 24 hours


def test_events_older_than_24_hours_are_ignored(w):
    for minutes in (25 * 60, 26 * 60, 30 * 60, 50 * 60):
        add(w, "get_logs", minutes)
    w.db.commit()
    model = FakeModel()
    assert score(w, scorer_for(model)) == SHORT
    assert model.calls == 0


def test_the_24_hour_cut_is_strict(w):
    for minutes in (1440, 100, 90, 80):  # the first one is EXACTLY 24 h old: out
        add(w, "get_logs", minutes)
    w.db.commit()
    assert score(w, scorer_for(FakeModel())) == SHORT       # 3 fresh events + current = 4 < 5
    add(w, "get_logs", 1439)                                 # one minute inside the limit: in
    w.db.commit()
    assert score(w, scorer_for(FakeModel())).reasons == ("ml=model", "ml_score=0.3000")


def test_stale_events_do_not_enter_the_features(w):
    specs = [("get_logs", 2400), ("restart_service", 1800),   # stale: 40 h and 30 h
             ("get_metrics", 1200), ("get_logs", 600), ("restart_service", 300), ("get_logs", 61)]
    fresh = []
    for tool, minutes in specs:
        ts = add(w, tool, minutes)
        if minutes < 1440:
            fresh.append(FeatureEvent(user_key=str(w.uid), service_key=(SVC, STAGING), tool_name=tool,
                                      outcome=EventOutcome.ALLOWED, timestamp=ts, off_hours=is_off_hours(ts)))
    w.db.commit()
    current = FeatureEvent(user_key=str(w.uid), service_key=(SVC, STAGING), tool_name="get_logs",
                           outcome=EventOutcome.PENDING, timestamp=NOW, off_hours=is_off_hours(NOW))
    expected = iso.matrix_for_model([compute_features(sorted(fresh, key=lambda e: e.timestamp), current)],
                                    iso.training_columns(False), ())
    model = FakeModel()
    assert score(w, scorer_for(model)).reasons == ("ml=model", "ml_score=0.3000")
    assert np.array_equal(model.last_X, expected)
    assert ml_scoring.WINDOW_MAX_AGE == timedelta(hours=24)


def test_a_user_whose_events_are_weeks_old_gets_the_short_window_marker(w):
    for days in (20, 21, 25, 40, 69):
        add(w, "get_logs", days * 24 * 60)
    w.db.commit()
    assert score(w, scorer_for(FakeModel(0.9))) == SHORT


def test_the_scorer_still_costs_exactly_two_selects(w):
    for minutes in (300, 200, 100, 50):
        add(w, "get_logs", minutes)
    w.db.commit()
    uid, scorer = w.uid, scorer_for(FakeModel())
    statements = []

    def spy(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(w.db.get_bind(), "before_cursor_execute", spy)
    try:
        scorer.score(w.db, user_id=uid, tool_name="get_logs", service_name=SVC, environment=STAGING, now=NOW)
    finally:
        event.remove(w.db.get_bind(), "before_cursor_execute", spy)
    assert len(statements) == 2


# --------------------------------------------------------------------------- #149: the switch


@pytest.mark.parametrize("raw", [None, "", "1", "true", "YES", " On "])
def test_switch_on_values_give_the_shared_scorer(monkeypatch, raw):
    monkeypatch.setattr(ml_scoring, "_scorer", None)
    if raw is None:
        monkeypatch.delenv("ML_SCORING_ENABLED", raising=False)
    else:
        monkeypatch.setenv("ML_SCORING_ENABLED", raw)
    assert ml_scoring_enabled() is True
    scorer = get_ml_scorer()
    assert isinstance(scorer, MlScorer) and get_ml_scorer() is scorer


@pytest.mark.parametrize("raw", ["0", "false", "No", "OFF"])
def test_switch_off_values_give_no_scorer(monkeypatch, raw):
    monkeypatch.setattr(ml_scoring, "_scorer", None)
    monkeypatch.setenv("ML_SCORING_ENABLED", raw)
    assert ml_scoring_enabled() is False
    assert get_ml_scorer() is None


def test_an_unknown_switch_value_keeps_ml_on_and_warns(monkeypatch, caplog):
    monkeypatch.setattr(ml_scoring, "_scorer", None)
    monkeypatch.setenv("ML_SCORING_ENABLED", "maybe")
    caplog.set_level(logging.WARNING, logger="app.gateway.ml_scoring")
    assert ml_scoring_enabled() is True
    assert isinstance(get_ml_scorer(), MlScorer)
    assert "Unknown ML_SCORING_ENABLED value 'maybe'" in caplog.text


def _post_read(client, auth_headers):
    rid = ("QA-ML3B-" + uuid.uuid4().hex)[:32]
    body = {"request_id": rid, "user_id": USER, "agent_id": "AG001", "tool": "get_logs",
            "arguments": {"service_name": SVC, "environment": "staging"}}
    return rid, client.post(PATH, json=body, headers=auth_headers(USER))


def _reasons(db, rid):
    db.rollback()
    return db.query(RiskAssessment).filter_by(request_id=rid).one().reasons


def test_the_route_uses_the_stub_when_the_switch_is_off(w, monkeypatch, auth_headers):
    monkeypatch.delitem(app.dependency_overrides, get_ml_scorer)   # the real dependency, not the test override
    monkeypatch.setenv("ML_SCORING_ENABLED", "off")
    rid, resp = _post_read(TestClient(app), auth_headers)
    assert resp.json()["decision"] == "ALLOW"
    assert _reasons(w.db, rid) == ["ml=stub"]


def test_the_route_does_not_use_the_stub_when_the_switch_is_on(w, monkeypatch, auth_headers):
    monkeypatch.delitem(app.dependency_overrides, get_ml_scorer)
    monkeypatch.delenv("ML_SCORING_ENABLED", raising=False)
    monkeypatch.setattr(ml_scoring, "_scorer", None)
    rid, resp = _post_read(TestClient(app), auth_headers)
    assert resp.json()["decision"] == "ALLOW"
    reasons = _reasons(w.db, rid)
    # a fresh user has no events: "ml=short_window" with the real model, "ml=unavailable" if the file is missing
    assert reasons in (["ml=short_window"], ["ml=unavailable"])
