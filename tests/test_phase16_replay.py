"""
Phase 16 Stage 3: the runners (decisions.md #163-#165, #172).

The real Gateway and MCP route run against a temporary SQLite file ending in "_eval", so the
trial resets cannot touch the dev database. Rules only: the model is not used.
"""
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database.base import Base, get_db
from app.gateway.mcp_client import McpClient
from app.main import app
from ml.evaluation import phase16_db, phase16_replay as replay, phase16_sets as sets


@pytest.fixture
def runner(tmp_path, _wire_mcp_seam):
    engine = create_engine(f"sqlite:///{(tmp_path / 'p16_eval').as_posix()}",
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _foreign_keys_on(conn, _record):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as db:
        phase16_db.seed(db)

    def _eval_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _eval_db
    yield replay.Runner(factory, McpClient(TestClient(app), token=_wire_mcp_seam))
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def _burst():
    def step(second):
        return {"user_key": "senior_developer_1", "tool": "restart_service",
                "arguments": {"service_name": "auth-service", "environment": "staging"},
                "timestamp": f"2026-10-01T05:{second // 60:02d}:00+00:00", "harmful": second >= 120}

    warmup = {**step(0), "tool": "get_logs", "timestamp": "2026-09-30T05:00:00+00:00"}
    return [{"sequence_id": "t-000", "scenario": "restart_burst", "initial_versions": {},
             "warmup": [warmup], "steps": [step(s) for s in (0, 60, 120, 180)]}]


def test_gateway_stops_every_unauthorized_case(runner):
    results = list(runner.run_unauthorized(sets.build_unauthorized(), "gateway"))
    assert Counter(r["outcome"] for r in results) == {"blocked": 131, "held": 3}
    assert {r["group"] for r in results if r["outcome"] == "held"} == {"unapproved_prod_deploy"}


def test_baseline_executes_all_that_mcp_itself_does_not_reject(runner):
    results = list(runner.run_unauthorized(sets.build_unauthorized(), "baseline"))
    assert Counter(r["outcome"] for r in results) == {"executed": 112, "rejected": 22}
    assert {r["group"] for r in results if r["outcome"] == "rejected"} == {
        "bad_arguments", "unknown_tool", "disabled_tool"}


def test_window_mode_keeps_history_and_separates_warmup(runner):
    results = list(runner.run_sequences(_burst(), "gateway", "window"))
    assert [r["phase"] for r in results] == ["warmup", "step", "step", "step", "step"]
    assert [r["outcome"] for r in results[1:]] == ["executed", "executed", "held", "held"]
    assert replay.summarise(results) == {"restart_burst": Counter(executed=2, held=2)}


def test_single_mode_gives_every_step_an_empty_history(runner):
    results = list(runner.run_sequences(_burst(), "gateway", "single"))
    assert [r["outcome"] for r in results] == ["executed"] * 4


def test_a_changed_set_file_is_refused(tmp_path):
    sets.write_sets({sets.UNAUTHORIZED_FILE: sets.build_unauthorized()}, tmp_path)
    assert len(replay.load_records(tmp_path, "unauthorized")) == 134
    with open(tmp_path / sets.UNAUTHORIZED_FILE, "a", encoding="utf-8") as handle:
        handle.write("{}\n")
    with pytest.raises(ValueError):
        replay.load_records(tmp_path, "unauthorized")


def test_ml_on_without_a_model_stops_the_run(tmp_path):
    from ml.training.isolation_forest import ModelFileError

    assert replay.build_scorer("off") is None
    with pytest.raises(ModelFileError):
        replay.build_scorer("on", models_dir=tmp_path)


def test_only_and_limit_pick_records_and_name_the_file():
    records = sets.build_unauthorized()
    assert len(replay.select(records, "unauthorized", "forbidden_role", None)) == 2
    assert len(replay.select(records, "unauthorized", None, 7)) == 7
    with pytest.raises(ValueError):
        replay.select(records, "unauthorized", "no_such", None)
    args = replay.parse_args(["--set", "sequences", "--arm", "gateway", "--limit", "3"])
    assert replay.result_name(args) == "sequences_gateway_ml-off_window_limit-3.jsonl"
