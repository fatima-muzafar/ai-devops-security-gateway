"""
Phase 14 Stage 3 (decisions.md #142-#147): the ML scorer and its wiring into the Gateway.
Uses a FAKE model object (score_samples returns a fixed value) and real behavior_events rows of throwaway users.
Request ids start with QA-ML-. Expected values are worked out by hand.
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database.base import SessionLocal  # noqa: F401  (kept for parity with other Gateway tests)
from app.database.behavior import add_behavior_event, is_off_hours
from app.database.enums import (
    Decision, Environment, EventOutcome, EventSource, ExecutionStatus, RiskLevel, Role, Sensitivity,
)
from app.database.models import (
    ApprovalRequest, BehaviorEvent, RiskAssessment, SecurityRequest, Service, ServiceStateHistory, Tool,
)
from app.gateway import ml_scoring
from app.gateway.auth import issue_token
from app.gateway.decision import APPROVAL_REASON
from app.gateway.mcp_client import McpResponse, get_mcp_client
from app.gateway.ml_scoring import MlAssessment, MlScorer, get_ml_scorer
from app.gateway.pipeline import GatewayRequest, evaluate
from app.gateway.risk import MARKER_ML_STUB, assess_risk
from app.main import app
from ml.features.window_features import FeatureEvent, compute_features
from ml.training import isolation_forest as iso
from qa_cleanup import delete_requests

PATH = "/api/gateway/tool-request"
USER, USER2, SVC = "qa_ml_admin", "qa_ml_admin2", "qa-ml-svc"
STAGING, PRODUCTION = Environment.STAGING, Environment.PRODUCTION
LOW, MEDIUM, HIGH = RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
THRESHOLDS = iso.Thresholds(0.5, 0.7)


class FakeModel:
    """score_samples returns -score, so the anomaly score is exactly `score`."""

    def __init__(self, score=0.4, boom=False):
        self.score, self.boom, self.calls, self.last_X = score, boom, 0, None

    def score_samples(self, X):
        self.calls += 1
        self.last_X = np.array(X)
        if self.boom:
            raise RuntimeError("boom")
        return np.full(len(X), -self.score)


def loaded_with(model):
    return iso.LoadedModel(model=model, meta={}, columns=iso.training_columns(False),
                           thresholds=THRESHOLDS, log1p_columns=())


def scorer_for(model):
    return MlScorer(loader=lambda d: loaded_with(model))


class FakeMcp:
    def __init__(self):
        self.calls = 0

    def execute(self, request_id, tool, arguments):
        self.calls += 1
        return McpResponse(200, {"result": {"ok": True}})


class CountingScorer:
    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def score(self, *args, **kwargs):
        self.calls += 1
        return self.inner.score(*args, **kwargs)


@pytest.fixture
def mlw(db, make_user, ag001_agent):
    admin = make_user(USER, Role.ADMIN)
    admin2 = make_user(USER2, Role.ADMIN)
    stg = Service(service_name=SVC, environment=STAGING, current_version=1, known_good_version=1,
                  owner_id=admin.id, status="healthy")
    prod = Service(service_name=SVC, environment=PRODUCTION, current_version=1, known_good_version=1,
                   owner_id=admin.id, status="healthy")
    db.add_all([stg, prod])
    db.commit()
    ids = [stg.id, prod.id]
    user_ids = [admin.id, admin2.id]
    tools = {t.tool_name: t for t in db.query(Tool).all()}
    yield SimpleNamespace(db=db, admin=admin, admin2=admin2, stg=stg, prod=prod, tools=tools,
                          agent=ag001_agent, uid=admin.id)
    db.rollback()
    db.query(BehaviorEvent).filter(BehaviorEvent.identity_id.in_(user_ids)).delete(synchronize_session=False)
    db.commit()
    delete_requests(db, SecurityRequest.service_id.in_(ids))
    db.query(ServiceStateHistory).filter(ServiceStateHistory.service_id.in_(ids)).delete(synchronize_session=False)
    db.query(Service).filter(Service.id.in_(ids)).delete(synchronize_session=False)
    db.commit()


def add(w, tool, minutes_before, outcome=EventOutcome.ALLOWED, service=None, user=None,
        source=EventSource.LIVE, base=NOW):
    ts = base - timedelta(minutes=minutes_before)
    add_behavior_event(w.db, identity_id=(user or w.admin).id, agent_id=w.agent.id, service=service or w.stg,
                       tool=w.tools[tool], outcome=outcome, timestamp=ts, source=source)
    return ts


def score(w, scorer, tool="get_logs", now=NOW, service=SVC, env=STAGING):
    return scorer.score(w.db, user_id=w.uid, tool_name=tool, service_name=service, environment=env, now=now)


def count_selects(db, fn):
    statements = []

    def spy(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", spy)
    try:
        fn()
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", spy)
    return len(statements)


# --------------------------------------------------------------------------- the scorer: windows and levels


def test_short_window_abstains_and_never_calls_the_model(mlw):
    add(mlw, "get_logs", 10)
    add(mlw, "get_logs", 5)
    mlw.db.commit()
    model = FakeModel(0.9)
    assert score(mlw, scorer_for(model)) == MlAssessment(LOW, ("ml=short_window",))  # 2 events + current = 3
    assert model.calls == 0


@pytest.mark.parametrize(
    "value, level, reasons",
    [
        (0.9, HIGH, ("ml_anomaly:high", "ml=model", "ml_score=0.9000")),
        (0.7, HIGH, ("ml_anomaly:high", "ml=model", "ml_score=0.7000")),
        (0.6999, MEDIUM, ("ml_anomaly:medium", "ml=model", "ml_score=0.6999")),
        (0.5, MEDIUM, ("ml_anomaly:medium", "ml=model", "ml_score=0.5000")),
        (0.4999, LOW, ("ml=model", "ml_score=0.4999")),
        (0.1, LOW, ("ml=model", "ml_score=0.1000")),
    ],
)
def test_full_window_levels_reasons_and_boundaries(mlw, value, level, reasons):
    for m in (50, 40, 30, 20):
        add(mlw, "get_logs", m)
    mlw.db.commit()
    model = FakeModel(value)
    assert score(mlw, scorer_for(model)) == MlAssessment(level, reasons)
    assert model.calls == 1


def _spec_a(w):
    return [("get_logs", 120, EventOutcome.ALLOWED, w.stg), ("restart_service", 90, EventOutcome.BLOCKED, w.prod),
            ("get_metrics", 50, EventOutcome.ALLOWED, w.stg), ("restart_service", 20, EventOutcome.FAILED, w.stg),
            ("get_logs", 5, EventOutcome.PENDING, w.prod), ("get_logs", 1, EventOutcome.ALLOWED, w.stg)]


def _spec_b(w):
    tools = ["get_logs", "restart_service", "get_metrics", "get_logs", "restart_service", "get_logs", "get_metrics", "get_logs"]
    minutes = [38, 34, 30, 26, 22, 16, 10, 4]
    return [(t, m, EventOutcome.ALLOWED, w.stg if i % 3 else w.prod) for i, (t, m) in enumerate(zip(tools, minutes))]


def _spec_c(w):
    return [("get_logs", 300, EventOutcome.ALLOWED, w.stg), ("restart_service", 240, EventOutcome.ALLOWED, w.stg),
            ("get_metrics", 180, EventOutcome.BLOCKED, w.prod), ("get_logs", 150, EventOutcome.ALLOWED, w.stg)]


@pytest.mark.parametrize("spec", [_spec_a, _spec_b, _spec_c], ids=["spread_over_hours", "eight_in_40_minutes", "only_old_events"])
def test_features_equal_the_pure_function_on_the_same_events(mlw, spec):
    events = spec(mlw)
    history = []
    for tool, minutes, outcome, svc in events:
        ts = add(mlw, tool, minutes, outcome, svc)
        history.append(FeatureEvent(user_key=str(mlw.uid), service_key=(svc.service_name, svc.environment),
                                    tool_name=tool, outcome=outcome, timestamp=ts, off_hours=is_off_hours(ts)))
    mlw.db.commit()
    history.sort(key=lambda e: e.timestamp)
    current = FeatureEvent(user_key=str(mlw.uid), service_key=(SVC, STAGING), tool_name="restart_service",
                           outcome=EventOutcome.PENDING, timestamp=NOW, off_hours=is_off_hours(NOW))
    expected = iso.matrix_for_model([compute_features(history, current)], iso.training_columns(False), ())
    model = FakeModel(0.3)
    result = score(mlw, scorer_for(model), tool="restart_service")
    assert result.reasons == ("ml=model", "ml_score=0.3000")
    assert np.array_equal(model.last_X, expected)


def test_only_live_events_of_this_identity_count(mlw):
    add(mlw, "get_logs", 10)  # the only live event of this user
    for m in (50, 40, 30, 20, 15):
        add(mlw, "get_logs", m, source=EventSource.SYNTHETIC)         # same user, but synthetic
        add(mlw, "get_logs", m + 1, user=mlw.admin2)                  # live, but another identity
    mlw.db.commit()
    model = FakeModel(0.9)
    assert score(mlw, scorer_for(model)) == MlAssessment(LOW, ("ml=short_window",))
    assert model.calls == 0


def test_an_event_newer_than_now_is_ignored_not_an_error(mlw):
    for m in (30, 20, 10, 5):
        add(mlw, "get_logs", m)
    add(mlw, "get_logs", -5)  # five minutes AFTER now
    mlw.db.commit()
    result = score(mlw, scorer_for(FakeModel(0.1)))
    assert result == MlAssessment(LOW, ("ml=model", "ml_score=0.1000"))


# --------------------------------------------------------------------------- the scorer: failures and cost


def test_unavailable_model_gives_low_marker_and_retries_only_after_60_seconds(mlw, caplog):
    for m in (50, 40, 30, 20):
        add(mlw, "get_logs", m)
    mlw.db.commit()
    state = {"t": 1000.0, "calls": 0, "ok": False}

    def loader(directory):
        state["calls"] += 1
        if not state["ok"]:
            raise iso.ModelFileError("nope")
        return loaded_with(FakeModel(0.9))

    scorer = MlScorer(loader=loader, clock=lambda: state["t"])
    caplog.set_level(logging.WARNING, logger="app.gateway.ml_scoring")
    assert score(mlw, scorer) == MlAssessment(LOW, ("ml=unavailable",))
    assert state["calls"] == 1
    assert "ML model unavailable" in caplog.text
    state["t"] = 1059.9
    assert score(mlw, scorer) == MlAssessment(LOW, ("ml=unavailable",))
    assert state["calls"] == 1                      # too early: no new load attempt
    state["ok"], state["t"] = True, 1060.0
    assert score(mlw, scorer).level is HIGH         # exactly 60 s later: retried and loaded
    assert state["calls"] == 2
    state["t"] = 5000.0
    score(mlw, scorer)
    assert state["calls"] == 2                      # loaded once, then kept


def test_a_scoring_error_gives_low_with_the_error_marker(mlw, caplog):
    for m in (50, 40, 30, 20):
        add(mlw, "get_logs", m)
    mlw.db.commit()
    caplog.set_level(logging.WARNING, logger="app.gateway.ml_scoring")
    assert score(mlw, scorer_for(FakeModel(boom=True))) == MlAssessment(LOW, ("ml=error",))
    assert "ML scoring failed" in caplog.text


def test_query_cost_is_two_selects_when_scored_and_zero_when_the_model_is_unavailable(mlw):
    for m in (50, 40, 30, 20):
        add(mlw, "get_logs", m)
    mlw.db.commit()
    uid = mlw.uid  # loaded before the spy: a refresh is not scorer cost
    scorer = scorer_for(FakeModel(0.3))
    assert count_selects(mlw.db, lambda: scorer.score(mlw.db, user_id=uid, tool_name="get_logs",
                                                      service_name=SVC, environment=STAGING, now=NOW)) == 2
    broken = MlScorer(loader=lambda d: (_ for _ in ()).throw(iso.ModelFileError("x")))
    assert count_selects(mlw.db, lambda: broken.score(mlw.db, user_id=uid, tool_name="get_logs",
                                                      service_name=SVC, environment=STAGING, now=NOW)) == 0


def test_risk_module_does_not_import_the_ml_scoring_module_at_runtime():
    text = Path(assess_risk.__code__.co_filename).read_text(encoding="utf-8")
    top_level = [ln for ln in text.splitlines() if ln.startswith(("from app.gateway.ml_scoring", "import ml"))]
    assert top_level == []
    assert "if TYPE_CHECKING" in text


# --------------------------------------------------------------------------- assess_risk with an MlAssessment


def _assess(db, tool, env, sensitivity, ml):
    return assess_risk(db, user_id=987654321, tool_name=tool, sensitivity=sensitivity, environment=env,
                       service_id=987654321, ml=ml)


def test_assess_risk_read_uses_the_ml_level_and_reasons(db):
    ml = MlAssessment(HIGH, ("ml_anomaly:high", "ml=model", "ml_score=0.9000"))
    r = _assess(db, "get_logs", STAGING, Sensitivity.LOW, ml)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (LOW, HIGH, HIGH)
    assert r.reasons == ["ml_anomaly:high", "ml=model", "ml_score=0.9000"]


def test_assess_risk_staging_restart_takes_ml_medium(db):
    ml = MlAssessment(MEDIUM, ("ml_anomaly:medium", "ml=model", "ml_score=0.6000"))
    r = _assess(db, "restart_service", STAGING, Sensitivity.MEDIUM, ml)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (LOW, MEDIUM, MEDIUM)
    assert r.reasons == list(ml.reasons)


def test_ml_low_cannot_lower_a_rule_level(db):
    low = MlAssessment(LOW, ("ml=model", "ml_score=0.1000"))
    r = _assess(db, "restart_service", PRODUCTION, Sensitivity.MEDIUM, low)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (MEDIUM, LOW, MEDIUM)
    assert r.reasons == ["production_targeting:medium", "ml=model", "ml_score=0.1000"]
    ml_medium = MlAssessment(MEDIUM, ("ml_anomaly:medium", "ml=model", "ml_score=0.6000"))
    r2 = _assess(db, "deploy_service", PRODUCTION, Sensitivity.HIGH, ml_medium)
    assert (r2.rule_risk_level, r2.ml_risk_level, r2.final_risk_level) == (HIGH, MEDIUM, HIGH)
    assert r2.reasons == ["production_targeting:high", "ml_anomaly:medium", "ml=model", "ml_score=0.6000"]


def test_assess_risk_without_ml_is_the_old_stub(db):
    r = _assess(db, "get_logs", STAGING, Sensitivity.LOW, None)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level, r.reasons) == (LOW, LOW, LOW, [MARKER_ML_STUB])
    r2 = _assess(db, "restart_service", STAGING, Sensitivity.MEDIUM, None)
    assert r2.reasons == [MARKER_ML_STUB] and r2.final_risk_level is LOW


# --------------------------------------------------------------------------- the real Gateway with a scorer


def _recent_events(w, n=4):
    base = datetime.now(timezone.utc)
    for m in (20, 15, 10, 5)[:n]:
        add(w, "get_logs", m, base=base)
    w.db.commit()


def _post(client, headers, tool, *, env="staging", who=USER, svc=SVC):
    rid = ("QA-ML-" + uuid.uuid4().hex)[:32]
    body = {"request_id": rid, "user_id": who, "agent_id": "AG001", "tool": tool,
            "arguments": {"service_name": svc, "environment": env}}
    return rid, client.post(PATH, json=body, headers=headers(who))


def _risk(db, rid):
    db.rollback()
    return db.query(RiskAssessment).filter_by(request_id=rid).one()


def test_ml_high_on_a_low_rule_read_becomes_approval_required(mlw, monkeypatch, auth_headers):
    _recent_events(mlw)
    fake = FakeMcp()
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: scorer_for(FakeModel(0.9)))
    monkeypatch.setitem(app.dependency_overrides, get_mcp_client, lambda: fake)
    rid, resp = _post(TestClient(app), auth_headers, "get_logs")
    assert resp.status_code == 200
    assert resp.json() == {"request_id": rid, "decision": "APPROVAL_REQUIRED", "reason": APPROVAL_REASON}
    assert fake.calls == 0
    r = _risk(mlw.db, rid)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (LOW, HIGH, HIGH)
    assert r.decision == Decision.APPROVAL_REQUIRED
    assert r.reasons == ["ml_anomaly:high", "ml=model", "ml_score=0.9000"]
    row = mlw.db.get(SecurityRequest, rid)
    assert (row.decision, row.execution_status) == (Decision.APPROVAL_REQUIRED, ExecutionStatus.NOT_EXECUTED)
    assert mlw.db.query(ApprovalRequest).filter_by(request_id=rid).count() == 1


def test_ml_low_keeps_a_low_rule_read_allowed(mlw, monkeypatch, auth_headers):
    _recent_events(mlw)
    fake = FakeMcp()
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: scorer_for(FakeModel(0.1)))
    monkeypatch.setitem(app.dependency_overrides, get_mcp_client, lambda: fake)
    rid, resp = _post(TestClient(app), auth_headers, "get_logs")
    assert resp.status_code == 200
    assert set(resp.json()) == {"request_id", "decision", "result"} and resp.json()["decision"] == "ALLOW"
    assert fake.calls == 1
    r = _risk(mlw.db, rid)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (LOW, LOW, LOW)
    assert r.reasons == ["ml=model", "ml_score=0.1000"]


def test_ml_low_cannot_lower_a_production_rule_level_in_the_pipeline(mlw, monkeypatch, auth_headers):
    _recent_events(mlw)
    fake = FakeMcp()
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: scorer_for(FakeModel(0.1)))
    monkeypatch.setitem(app.dependency_overrides, get_mcp_client, lambda: fake)
    rid, resp = _post(TestClient(app), auth_headers, "restart_service", env="production")
    assert resp.json()["decision"] == "APPROVAL_REQUIRED" and fake.calls == 0
    r = _risk(mlw.db, rid)
    assert (r.rule_risk_level, r.ml_risk_level, r.final_risk_level) == (MEDIUM, LOW, MEDIUM)
    assert r.reasons == ["production_targeting:medium", "ml=model", "ml_score=0.1000"]


def test_a_short_window_in_the_pipeline_is_recorded_and_allowed(mlw, monkeypatch, auth_headers):
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: scorer_for(FakeModel(0.9)))
    rid, resp = _post(TestClient(app), auth_headers, "get_logs")
    assert resp.json()["decision"] == "ALLOW"
    r = _risk(mlw.db, rid)
    assert (r.ml_risk_level, r.final_risk_level) == (LOW, LOW)
    assert r.reasons == ["ml=short_window"]


def test_without_a_scorer_the_pipeline_still_writes_the_stub_marker(mlw, auth_headers):
    rid, resp = _post(TestClient(app), auth_headers, "get_logs")  # conftest override = no scorer
    assert resp.json()["decision"] == "ALLOW"
    assert _risk(mlw.db, rid).reasons == [MARKER_ML_STUB]


def test_a_block_is_never_scored(mlw, monkeypatch, auth_headers):
    _recent_events(mlw)
    spy = CountingScorer(scorer_for(FakeModel(0.9)))
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: spy)
    monkeypatch.setitem(app.dependency_overrides, get_mcp_client, lambda: FakeMcp())
    client = TestClient(app)
    _, blocked = _post(client, auth_headers, "no_such_tool")
    assert blocked.json()["decision"] == "BLOCK" and spy.calls == 0
    _, scored = _post(client, auth_headers, "get_logs")
    assert scored.json()["decision"] == "APPROVAL_REQUIRED" and spy.calls == 1


def test_an_ml_escalated_read_runs_after_a_second_admin_approves(mlw, monkeypatch, auth_headers):
    _recent_events(mlw)
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: scorer_for(FakeModel(0.9)))
    client = TestClient(app)
    rid, resp = _post(client, auth_headers, "get_logs")
    assert resp.json()["decision"] == "APPROVAL_REQUIRED"
    mlw.db.rollback()
    approval_id = mlw.db.query(ApprovalRequest).filter_by(request_id=rid).one().id
    done = client.post(f"/api/approvals/{approval_id}/approve", json={"reason": "ok"}, headers=auth_headers(USER2))
    assert done.status_code == 200
    assert done.json()["approval_status"] == "approved" and done.json()["outcome"] == "executed"
    mlw.db.rollback()
    row = mlw.db.get(SecurityRequest, rid)
    assert (row.decision, row.execution_status) == (Decision.APPROVAL_REQUIRED, ExecutionStatus.EXECUTED)


def test_evaluate_with_a_scorer_stays_read_only(mlw):
    _recent_events(mlw)
    token, _ = issue_token(USER)
    req = GatewayRequest(request_id="QA-ML-eval" + uuid.uuid4().hex[:10], user_id=USER, agent_id="AG001",
                         tool="get_logs", arguments={"service_name": SVC, "environment": "staging"},
                         raw_request={}, token=token)
    db = mlw.db

    def counts():
        db.rollback()
        return (db.query(SecurityRequest).count(), db.query(RiskAssessment).count(), db.query(BehaviorEvent).count())

    before = counts()
    verdict = evaluate(db, req, ml_scorer=scorer_for(FakeModel(0.9)))
    assert counts() == before
    assert verdict.decision is Decision.APPROVAL_REQUIRED
    assert (verdict.risk.rule_risk_level, verdict.risk.ml_risk_level, verdict.risk.final_risk_level) == (LOW, HIGH, HIGH)


def test_get_ml_scorer_returns_one_shared_scorer():
    ml_scoring._scorer = None
    a, b = get_ml_scorer(), get_ml_scorer()
    assert a is b and isinstance(a, MlScorer)
    ml_scoring._scorer = None
