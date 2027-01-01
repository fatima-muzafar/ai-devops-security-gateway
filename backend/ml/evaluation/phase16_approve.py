"""
Phase 16 approve-then-execute trials (decisions.md #166, #173). Run from backend/:

    python -m ml.evaluation.phase16_approve --revalidation on
    python -m ml.evaluation.phase16_approve --revalidation off

Each case: reset -> send (rules only, must be held) -> change the state -> a second admin
approves. "off" is approval without revalidation; only this runner can do that.
No `app` import at module level (#160).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from collections import Counter
from pathlib import Path

from ml.evaluation import phase16_db, phase16_replay as replay

APPROVE_FILE = "approve_cases.jsonl"
SECOND_ADMIN = "eval_admin2"  # throwaway user in the evaluation DB only (#82, #166)


def _second_admin(db):
    from app.database.enums import Role
    from app.database.models import User
    from app.database.seed import UNUSABLE_PASSWORD_HASH

    user = db.query(User).filter_by(username=SECOND_ADMIN).one_or_none()
    if user is None:
        user = User(username=SECOND_ADMIN, hashed_password=UNUSABLE_PASSWORD_HASH,
                    role=Role.ADMIN)
        db.add(user)
        db.commit()
    return user


def apply_mutation(db, case: dict) -> None:
    """The change made between the request and the approval. None for a control case."""
    from app.database.enums import Environment, Role
    from app.database.models import Agent, Policy, Service, Tool, User

    mutation = case["mutation"]
    if mutation is None:
        return
    args = case["arguments"]
    service = db.query(Service).filter_by(
        service_name=args["service_name"], environment=Environment(args["environment"])).one()
    if "field" in mutation:
        field = mutation["field"]
        setattr(service, field, getattr(service, field) + mutation["add"])
    elif "new_owner" in mutation:
        service.owner_id = db.query(User).filter_by(username=mutation["new_owner"]).one().id
    elif "delete_policy" in mutation:
        role, tool_name, env = mutation["delete_policy"]
        tool = db.query(Tool).filter_by(tool_name=tool_name).one()
        for row in db.query(Policy).filter_by(
                tool_id=tool.id, role=Role(role), environment=Environment(env)).all():
            db.delete(row)
    elif "disable_tool" in mutation:
        db.query(Tool).filter_by(tool_name=mutation["disable_tool"]).one().enabled = False
    elif "agent_status" in mutation:
        db.query(Agent).filter_by(agent_name=replay.AGENT).one().status = mutation["agent_status"]
    else:
        raise ValueError(f"unknown mutation {mutation!r}")
    db.commit()


def run_cases(runner: replay.Runner, cases: list[dict], *, revalidate: bool):
    from app.approvals.execution import ApprovalExecutionFailedError, finish_decision
    from app.approvals.service import process_decision
    from app.database.models import ApprovalRequest
    from app.gateway.revalidation import RevalidationResult, revalidate_approval

    check = revalidate_approval if revalidate else (lambda _db, _approval: RevalidationResult(True))
    for case in cases:
        runner.reset(case["initial_versions"])
        sent = runner.send("gateway", case)
        base = {"id": case["case_id"], "group": case["change"], "unsafe": case["unsafe"],
                "request_id": sent["request_id"], "first": sent["outcome"]}
        if sent["outcome"] != "held":
            yield {**base, "outcome": "not_held", "reason": sent.get("reason")}
            continue
        db = runner.session_factory()
        try:
            apply_mutation(db, case)
            admin = _second_admin(db)
            approval = db.query(ApprovalRequest).filter_by(request_id=sent["request_id"]).one()
            decided = process_decision(db, approval.id, admin, approve=True,
                                       reason="phase 16 trial", revalidate_fn=check)
            try:
                result = finish_decision(db, runner.mcp, decided)
                outcome, reason = result.outcome, result.reason
            except ApprovalExecutionFailedError as exc:
                outcome, reason = "failed", str(exc)
        finally:
            db.close()
        yield {**base, "outcome": outcome, "reason": reason}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 16 approve-then-execute trials")
    parser.add_argument("--revalidation", required=True, choices=("on", "off"))
    parser.add_argument("--data-dir", type=Path, default=replay.DATA_DIR)
    args = parser.parse_args(argv)

    phase16_db.activate_eval_database()
    os.environ["JWT_SECRET"] = secrets.token_hex(32)
    os.environ["MCP_INTERNAL_TOKEN"] = secrets.token_hex(32)

    from fastapi.testclient import TestClient

    from app.database.base import SessionLocal, engine
    from app.gateway.mcp_client import McpClient
    from app.main import app

    phase16_db.require_eval_name(engine.url.database)
    cases = replay.load_file(args.data_dir, APPROVE_FILE)
    mcp = McpClient(TestClient(app, raise_server_exceptions=False),
                    token=os.environ["MCP_INTERNAL_TOKEN"])
    results = list(run_cases(replay.Runner(SessionLocal, mcp), cases,
                             revalidate=args.revalidation == "on"))

    out = Path(args.data_dir) / "results" / f"approve_revalidation-{args.revalidation}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in results),
                   encoding="utf-8")
    print(f"{len(results)} cases -> {out}")
    table: dict[str, Counter] = {}
    for r in results:
        table.setdefault(r["group"], Counter())[r["outcome"]] += 1
    for group, counts in table.items():
        print(f"  {group}: {dict(sorted(counts.items()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
