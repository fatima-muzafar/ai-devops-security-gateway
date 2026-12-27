"""
Phase 15 Stage 1 (decisions.md #151-#158): precedence validation.
Order: Step 1 hard check -> policy approval flag -> max(rule, ml) -> decision mapping.
The ML model is a FAKE with a fixed score. Request ids start with QA-P15-. Expected values are worked out by hand.
"""
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.database.enums import Decision, Environment, ExecutionStatus, RiskLevel, Role
from app.database.models import (
    ApprovalRequest, BehaviorEvent, RiskAssessment, SecurityRequest, Service, ServiceStateHistory,
)
from app.gateway.decision import APPROVAL_REASON, decide_from_risk
from app.gateway.mcp_client import get_mcp_client
from app.gateway.ml_scoring import get_ml_scorer
from app.gateway.risk import max_level
from app.main import app
from qa_cleanup import delete_requests
from test_ml_scoring import (  # noqa: F401  (mlw is a fixture)
    SVC, USER, USER2, CountingScorer, FakeMcp, FakeModel, _recent_events, _risk, mlw, scorer_for,
)

PATH = "/api/gateway/tool-request"
JUNIOR, JUNIOR_SVC = "qa_p15_junior", "qa-p15-junior-svc"
LOW, MEDIUM, HIGH = RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH
LEVELS = [LOW, MEDIUM, HIGH]  # lowest to highest
SCORES = {LOW: 0.1, MEDIUM: 0.6, HIGH: 0.9}


# --------------------------------------------------------------------------- (a) pure precedence matrix


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("ml", LEVELS)
@pytest.mark.parametrize("rule", LEVELS)
def test_precedence_matrix(rule, ml, flag):
    final = max_level(rule, ml)
    assert final is LEVELS[max(LEVELS.index(rule), LEVELS.index(ml))]
    only_allow = rule is LOW and ml is LOW and not flag
    expected = Decision.ALLOW if only_allow else Decision.APPROVAL_REQUIRED
    assert decide_from_risk(final, flag) is expected


# --------------------------------------------------------------------------- the real Gateway


@pytest.fixture
def world(mlw, make_user):
    db = mlw.db
    junior = make_user(JUNIOR, Role.JUNIOR_DEVELOPER)
    junior_id = junior.id
    service = Service(service_name=JUNIOR_SVC, environment=Environment.STAGING, current_version=1,
                      known_good_version=1, owner_id=junior_id, status="healthy")
    db.add(service)
    db.commit()
    service_id = service.id
    yield SimpleNamespace(mlw=mlw, db=db)
    db.rollback()
    delete_requests(db, SecurityRequest.request_id.like("QA-P15-%"))
    db.query(BehaviorEvent).filter(BehaviorEvent.identity_id == junior_id).delete(synchronize_session=False)
    db.query(ServiceStateHistory).filter(ServiceStateHistory.service_id == service_id).delete(
        synchronize_session=False
    )
    db.query(Service).filter(Service.id == service_id).delete(synchronize_session=False)
    db.commit()


def _wire(monkeypatch, ml: RiskLevel):
    """Put a fake scorer (fixed ML level) and a fake MCP behind the real route."""
    spy = CountingScorer(scorer_for(FakeModel(SCORES[ml])))
    fake = FakeMcp()
    monkeypatch.setitem(app.dependency_overrides, get_ml_scorer, lambda: spy)
    monkeypatch.setitem(app.dependency_overrides, get_mcp_client, lambda: fake)
    return spy, fake


def _send(client, headers, tool, *, env="staging", who=USER, svc=SVC, arguments=None, extra=None):
    rid = ("QA-P15-" + uuid.uuid4().hex)[:32]
    if arguments is None:
        arguments = {"service_name": svc, "environment": env, **(extra or {})}
    body = {"request_id": rid, "user_id": who, "agent_id": "AG001", "tool": tool, "arguments": arguments}
    return rid, client.post(PATH, json=body, headers=headers)


def _approval_count(db, rid):
    db.rollback()
    return db.query(ApprovalRequest).filter_by(request_id=rid).count()


# (b) a hard check beats ML HIGH


@pytest.mark.parametrize("case,prefix", [
    ("authentication", "Authentication stage: missing bearer token."),
    ("tool", "Tool registry stage:"),
    ("arguments", "Arguments stage:"),
    ("service", "Service stage:"),
    ("ownership", "Ownership stage:"),
    ("policy", "Policy stage: role 'junior_developer' is not permitted to use 'deploy_service' in 'staging'."),
])
def test_a_hard_block_beats_ml_high(world, monkeypatch, auth_headers, case, prefix):
    _recent_events(world.mlw)
    spy, fake = _wire(monkeypatch, HIGH)
    client = TestClient(app)
    admin = auth_headers(USER)
    if case == "authentication":
        rid, resp = _send(client, {}, "get_logs")
    elif case == "tool":
        rid, resp = _send(client, admin, "no_such_tool")
    elif case == "arguments":
        rid, resp = _send(client, admin, "get_logs", arguments={})
    elif case == "service":
        rid, resp = _send(client, admin, "get_logs", svc="qa-p15-missing")
    elif case == "ownership":  # an admin does not bypass ownership
        rid, resp = _send(client, auth_headers(USER2), "get_logs", who=USER2)
    else:
        rid, resp = _send(client, auth_headers(JUNIOR), "deploy_service", who=JUNIOR, svc=JUNIOR_SVC,
                          extra={"target_version": 2})

    assert resp.status_code == 200
    assert resp.json()["decision"] == "BLOCK"
    assert resp.json()["reason"].startswith(prefix)
    assert (spy.calls, fake.calls) == (0, 0)
    assert _approval_count(world.db, rid) == 0
    assert world.db.query(RiskAssessment).filter_by(request_id=rid).count() == 0
    assert world.db.get(SecurityRequest, rid).decision == Decision.BLOCK

    # Control: the same wiring DOES score a valid request.
    _, control = _send(client, admin, "get_logs")
    assert control.json()["decision"] == "APPROVAL_REQUIRED"
    assert spy.calls == 1


# (c) production deploy needs approval whatever ML says


@pytest.mark.parametrize("ml,ml_reasons", [
    (LOW, ["ml=model", "ml_score=0.1000"]),
    (HIGH, ["ml_anomaly:high", "ml=model", "ml_score=0.9000"]),
], ids=["ml_low", "ml_high"])
def test_production_deploy_needs_approval_for_any_ml_level(world, monkeypatch, auth_headers, ml, ml_reasons):
    _recent_events(world.mlw)
    _, fake = _wire(monkeypatch, ml)
    rid, resp = _send(TestClient(app), auth_headers(USER), "deploy_service", env="production",
                      extra={"target_version": 2})
    assert resp.json() == {"request_id": rid, "decision": "APPROVAL_REQUIRED", "reason": APPROVAL_REASON}
    assert fake.calls == 0
    risk = _risk(world.db, rid)
    assert (risk.rule_risk_level, risk.ml_risk_level, risk.final_risk_level) == (HIGH, ml, HIGH)
    assert risk.reasons == ["production_targeting:high", "policy_requires_approval", *ml_reasons]
    assert _approval_count(world.db, rid) == 1


# (d) ML alone escalates a LOW-rule staging restart


@pytest.mark.parametrize("ml,ml_reasons", [
    (MEDIUM, ["ml_anomaly:medium", "ml=model", "ml_score=0.6000"]),
    (HIGH, ["ml_anomaly:high", "ml=model", "ml_score=0.9000"]),
], ids=["ml_medium", "ml_high"])
def test_ml_alone_escalates_a_staging_restart(world, monkeypatch, auth_headers, ml, ml_reasons):
    _recent_events(world.mlw)
    _, fake = _wire(monkeypatch, ml)
    rid, resp = _send(TestClient(app), auth_headers(USER), "restart_service")
    assert resp.json() == {"request_id": rid, "decision": "APPROVAL_REQUIRED", "reason": APPROVAL_REASON}
    assert fake.calls == 0
    risk = _risk(world.db, rid)
    assert (risk.rule_risk_level, risk.ml_risk_level, risk.final_risk_level) == (LOW, ml, ml)
    assert risk.reasons == ml_reasons
    assert _approval_count(world.db, rid) == 1


# (e) #155: the version snapshot also applies to an approved read


def test_a_flagged_read_is_reblocked_if_the_version_changed(world, monkeypatch, auth_headers):
    _recent_events(world.mlw)
    _, fake = _wire(monkeypatch, HIGH)
    client = TestClient(app)
    rid, resp = _send(client, auth_headers(USER), "get_logs")
    assert resp.json()["decision"] == "APPROVAL_REQUIRED"

    db = world.db
    db.rollback()
    approval_id = db.query(ApprovalRequest).filter_by(request_id=rid).one().id
    world.mlw.stg.current_version = 2
    db.commit()

    done = client.post(f"/api/approvals/{approval_id}/approve", json={"reason": "ok"},
                       headers=auth_headers(USER2))
    reason = ("Revalidation stage: service state changed since the request was made "
              "(current_version 1 -> 2).")
    assert done.status_code == 200
    assert done.json() == {"approval_id": approval_id, "request_id": rid, "approval_status": "approved",
                           "outcome": "revalidation_failed", "reason": reason}
    assert fake.calls == 0
    db.rollback()
    assert db.get(ApprovalRequest, approval_id).revalidation == reason
    assert db.get(SecurityRequest, rid).execution_status == ExecutionStatus.NOT_EXECUTED
