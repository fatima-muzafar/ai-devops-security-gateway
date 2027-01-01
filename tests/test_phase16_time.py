"""
Phase 16 Stage 1: simulated time through the Gateway pipeline (decisions.md #162, #170).

Request ids start with QA-P16T-. The instants below are in the past compared with the real
clock, so the S3 test only works if the rules receive `now` and created_at stores it.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.database.enums import Decision, Environment, RiskLevel, Role
from app.database.models import (
    BehaviorEvent, RiskAssessment, SecurityRequest, Service, ServiceStateHistory,
)
from app.gateway.auth import issue_token
from app.gateway.mcp_client import McpResponse
from app.gateway.ml_scoring import MlAssessment
from app.gateway.pipeline import GatewayRequest, handle_tool_request
from app.gateway.risk import COND_S3
from app.main import app
from qa_cleanup import delete_requests

USER, SVC = "qa_p16t_admin", "qa-p16t-svc"
DAY = datetime(2026, 10, 12, 5, 0, tzinfo=timezone.utc)  # 10:00 at UTC+5
NIGHT = datetime(2026, 10, 12, 20, 0, tzinfo=timezone.utc)  # 01:00 at UTC+5


class OkMcp:
    def execute(self, request_id, tool, arguments):
        return McpResponse(200, {"result": {"ok": True}})


class World:
    def __init__(self, db):
        self.db = db

    def send(self, now=None, tool="get_logs", scorer=None):
        rid = ("QA-P16T-" + uuid.uuid4().hex)[:32]
        args = {"service_name": SVC, "environment": "staging"}
        req = GatewayRequest(
            request_id=rid, user_id=USER, agent_id="AG001", tool=tool, arguments=args,
            raw_request={}, token=issue_token(USER)[0])
        response = handle_tool_request(self.db, OkMcp(), req, ml_scorer=scorer, now=now)
        return rid, response["decision"]

    def row(self, rid):
        self.db.rollback()
        return self.db.get(SecurityRequest, rid)

    def event(self, rid):
        self.db.rollback()
        return self.db.query(BehaviorEvent).filter_by(request_id=rid).one()


@pytest.fixture
def w(db, make_user, ag001_agent):
    user = make_user(USER, Role.ADMIN)
    service = Service(service_name=SVC, environment=Environment.STAGING, current_version=1,
                      known_good_version=1, owner_id=user.id, status="healthy")
    db.add(service)
    db.commit()
    service_id = service.id
    yield World(db)
    db.rollback()
    delete_requests(db, SecurityRequest.service_id == service_id)
    db.query(ServiceStateHistory).filter_by(service_id=service_id).delete()
    db.query(Service).filter_by(id=service_id).delete()
    db.commit()


def test_given_time_is_stored_on_the_audit_row_and_the_event(w):
    rid, _ = w.send(now=DAY)
    assert w.row(rid).created_at == DAY
    event = w.event(rid)
    assert event.timestamp == DAY and event.off_hours_flag is False


def test_given_night_time_sets_the_off_hours_flag(w):
    rid, _ = w.send(now=NIGHT)
    assert w.event(rid).off_hours_flag is True


def test_without_a_time_the_real_clock_is_used(w):
    rid, _ = w.send()
    # wide margin: the database clock (Docker) and the Python clock can differ
    assert abs(w.row(rid).created_at - datetime.now(timezone.utc)) < timedelta(minutes=5)


def test_time_without_a_zone_is_rejected_and_nothing_is_written(w):
    with pytest.raises(ValueError):
        w.send(now=datetime(2026, 10, 12, 5, 0))
    w.db.rollback()
    assert w.db.query(SecurityRequest).filter(SecurityRequest.request_id.like("QA-P16T-%")).count() == 0


def test_third_restart_within_simulated_five_minutes_is_held(w):
    sent = [w.send(now=DAY + timedelta(seconds=s), tool="restart_service") for s in (0, 60, 120)]
    assert [d for _, d in sent] == ["ALLOW", "ALLOW", "APPROVAL_REQUIRED"]
    risk = w.db.query(RiskAssessment).filter_by(request_id=sent[2][0]).one()
    assert risk.rule_risk_level is RiskLevel.MEDIUM and COND_S3 in risk.reasons
    assert w.row(sent[2][0]).decision is Decision.APPROVAL_REQUIRED


def test_restarts_six_simulated_minutes_apart_are_not_held(w):
    decisions = [w.send(now=DAY + timedelta(minutes=m), tool="restart_service")[1] for m in (0, 6, 12)]
    assert decisions == ["ALLOW", "ALLOW", "ALLOW"]


def test_the_ml_scorer_receives_the_same_time(w):
    seen = []

    class Scorer:
        def score(self, db, **kwargs):
            seen.append(kwargs["now"])
            return MlAssessment(RiskLevel.LOW, ("ml=model",))

    w.send(now=DAY, scorer=Scorer())
    assert seen == [DAY]


def test_the_http_route_ignores_a_time_in_the_body(w):
    rid = ("QA-P16T-" + uuid.uuid4().hex)[:32]
    token = issue_token(USER)[0]
    response = TestClient(app).post(
        "/api/gateway/tool-request",
        headers={"Authorization": f"Bearer {token}"},
        json={"request_id": rid, "user_id": USER, "agent_id": "AG001", "tool": "get_logs",
              "arguments": {"service_name": SVC, "environment": "staging"},
              "now": "2020-01-01T00:00:00+00:00"},
    )
    assert response.status_code == 200 and response.json()["decision"] == "ALLOW"
    assert w.row(rid).created_at.year >= 2026
