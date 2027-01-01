"""
Phase 16 Stage 1: the evaluation database guard, seed and reset (decisions.md #160, #170).

The destructive functions run only on a temporary SQLite file whose name ends in "_eval",
never on the Postgres dev database.
"""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.database.base import Base
from app.database.enums import ChangeType, Decision, Environment, EventOutcome, RiskLevel
from app.database.models import (
    Agent, ApprovalRequest, BehaviorEvent, Policy, RiskAssessment, SecurityRequest, Service,
    ServiceStateHistory, Tool, User,
)
from ml.evaluation import phase16_db as p16

DEV = "postgresql://u:secret@localhost:5432/devops_gateway"


@pytest.mark.parametrize("name", ["devops_gateway", "devops_gateway_eval_old", "", None])
def test_non_eval_names_are_refused(name):
    with pytest.raises(p16.NotEvalDatabaseError):
        p16.require_eval_name(name)


def test_eval_name_is_accepted():
    p16.require_eval_name("devops_gateway_eval")


def test_eval_url_changes_only_the_database():
    assert p16.eval_url_from(DEV) == "postgresql://u:secret@localhost:5432/devops_gateway_eval"


def test_activation_refuses_when_the_app_is_already_on_the_dev_database(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DEV)  # the test process already imported app.database.base
    with pytest.raises(p16.NotEvalDatabaseError):
        p16.activate_eval_database()


def test_reset_refuses_a_dev_session_before_touching_it():
    class DevSession:
        def get_bind(self):
            return SimpleNamespace(url=SimpleNamespace(database="devops_gateway"))

        def __getattr__(self, name):
            raise AssertionError(f"session.{name} was used")

    with pytest.raises(p16.NotEvalDatabaseError):
        p16.reset_trial(DevSession())


@pytest.fixture
def eval_db(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'p16_eval').as_posix()}")

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(conn, _record):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = Session(engine, autoflush=False)
    yield session
    session.close()
    engine.dispose()


def _counts(db):
    return [db.query(m).count() for m in (Tool, User, Service, Agent, Policy)]


def test_seed_is_complete_and_idempotent(eval_db):
    p16.seed(eval_db)
    p16.seed(eval_db)
    assert _counts(eval_db) == [5, 4, 6, 1, 25]


def test_reset_clears_history_and_restores_the_seed(eval_db):
    db = eval_db
    p16.seed(db)
    service = db.query(Service).filter_by(
        service_name="payment-service", environment=Environment.STAGING).one()
    tool = db.query(Tool).filter_by(tool_name="restart_service").one()
    user = db.query(User).filter_by(username="admin").one()
    agent = db.query(Agent).one()
    owner_before = service.owner_id

    db.add(SecurityRequest(request_id="r1", arguments={}, raw_request={},
                           decision=Decision.APPROVAL_REQUIRED))
    db.commit()
    db.add_all([
        RiskAssessment(request_id="r1", rule_risk_level=RiskLevel.LOW, ml_risk_level=RiskLevel.LOW,
                       final_risk_level=RiskLevel.LOW, decision=Decision.ALLOW, reasons=[],
                       is_production=False),
        ApprovalRequest(request_id="r1", state_snapshot={}),
        BehaviorEvent(identity_id=user.id, agent_id=agent.id, service_id=service.id,
                      environment=service.environment, tool_id=tool.id,
                      outcome=EventOutcome.PENDING, off_hours_flag=False, request_id="r1",
                      timestamp=datetime(2026, 10, 12, tzinfo=timezone.utc)),
        ServiceStateHistory(service_id=service.id, change_type=ChangeType.RESTART,
                            status_before="healthy", status_after="healthy"),
    ])
    service.current_version = 9
    service.known_good_version = 8
    service.status = "broken"
    service.owner_id = user.id
    tool.enabled = False
    agent.status = "disabled"
    db.delete(db.query(Policy).first())
    db.commit()

    p16.reset_trial(db)

    for model in (SecurityRequest, RiskAssessment, ApprovalRequest, BehaviorEvent,
                  ServiceStateHistory):
        assert db.query(model).count() == 0, model.__name__
    db.refresh(service)
    assert (service.current_version, service.known_good_version, service.status) == (1, 1, "healthy")
    assert service.owner_id == owner_before
    assert tool.enabled is True and agent.status == "active"
    assert _counts(db) == [5, 4, 6, 1, 25]


def test_app_never_imports_the_phase16_runner():
    app_dir = Path(p16.BACKEND_DIR) / "app"
    offenders = [str(f) for f in app_dir.rglob("*.py") if "phase16" in f.read_text(encoding="utf-8")]
    assert offenders == []
