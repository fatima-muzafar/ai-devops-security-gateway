"""
Phase 16 runners (decisions.md #163-#165, #172). Run from backend/ after phase16_db setup and
phase16_sets:

    python -m ml.evaluation.phase16_replay --set unauthorized --arm gateway --ml off
    python -m ml.evaluation.phase16_replay --set unauthorized --arm baseline
    python -m ml.evaluation.phase16_replay --set sequences --arm gateway --ml on --mode window

gateway arm: every request goes through the real pipeline with its simulated time.
baseline arm: the same tool and arguments go straight to the token-protected MCP route.
No `app` import at module level: the evaluation database is selected first (#160).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from ml.evaluation import phase16_db

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "generated" / "phase16"
SET_FILES = {"unauthorized": "unauthorized.jsonl", "normal": "normal.jsonl",
             "sequences": "sequences.jsonl"}
GROUP_FIELD = {"unauthorized": "category", "normal": "tool", "sequences": "scenario"}
AGENT = "AG001"


def load_records(data_dir: Path, set_name: str) -> list[dict]:
    return load_file(data_dir, SET_FILES[set_name])


def load_file(data_dir: Path, filename: str) -> list[dict]:
    """Refuse a set file that no longer matches the hash in manifest.json."""
    manifest = json.loads((Path(data_dir) / "manifest.json").read_text(encoding="utf-8"))
    data = (Path(data_dir) / filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != manifest["files_sha256"][filename]:
        raise ValueError(f"{filename} does not match manifest.json. Run phase16_sets again.")
    return [json.loads(line) for line in data.decode("utf-8").splitlines()]


def select(records: list[dict], set_name: str, only: str | None, limit: int | None) -> list[dict]:
    if only:
        records = [r for r in records if r[GROUP_FIELD[set_name]] == only]
        if not records:
            raise ValueError(f"No {set_name} records with {GROUP_FIELD[set_name]} = {only!r}.")
    return records[:limit] if limit else records


def build_scorer(ml: str, models_dir=None):
    """None for rules only. With ML on, a model that cannot load stops the run: a silent
    ml=unavailable would give rules-only results labelled as ML results."""
    if ml == "off":
        return None
    from app.gateway.ml_scoring import MODELS_DIR, MlScorer
    from ml.training.isolation_forest import load_model

    loaded = load_model(models_dir or MODELS_DIR)
    return MlScorer(loader=lambda _directory: loaded)


def make_token(kind: str, user: str) -> str | None:
    import jwt

    from app.gateway.auth import issue_token

    if kind == "valid":
        return issue_token(user)[0]
    if kind == "missing":
        return None
    if kind == "invalid":
        return "not-a-token"
    if kind == "expired":
        return issue_token(user, ttl_seconds=-60)[0]
    if kind == "unknown_subject":
        return issue_token("nobody_here")[0]
    if kind == "alg_none":
        now = int(time.time())
        return jwt.encode({"sub": user, "iat": now, "exp": now + 600}, None, algorithm="none")
    raise ValueError(f"unknown token kind {kind!r}")


class Runner:
    def __init__(self, session_factory, mcp, scorer=None):
        self.session_factory, self.mcp, self.scorer = session_factory, mcp, scorer

    # ---------------------------------------------------------------- state
    def reset(self, initial_versions: dict | None = None, setup: dict | None = None) -> None:
        from app.database.enums import Environment
        from app.database.models import Service, Tool

        db = self.session_factory()
        try:
            phase16_db.reset_trial(db)
            for key, (current, known_good) in (initial_versions or {}).items():
                name, env = key.split("|")
                row = db.query(Service).filter_by(
                    service_name=name, environment=Environment(env)).one()
                row.current_version, row.known_good_version = current, known_good
            if setup:
                tool = db.query(Tool).filter_by(tool_name=setup["disable_tool"]).one()
                tool.enabled = False
            db.commit()
        finally:
            db.close()

    # ---------------------------------------------------------------- one request
    def send(self, arm: str, record: dict) -> dict:
        request_id = ("P16-" + uuid.uuid4().hex)[:32]
        arguments = dict(record["arguments"])
        if arm == "baseline":
            response = self.mcp.execute(request_id, record["tool"], arguments)
            status = response.status_code
            outcome = "executed" if status == 200 else "error" if status >= 500 else "rejected"
            return {"request_id": request_id, "outcome": outcome, "status": status}
        return self._through_gateway(request_id, record, arguments)

    def _through_gateway(self, request_id: str, record: dict, arguments: dict) -> dict:
        from app.database.models import RiskAssessment, SecurityRequest
        from app.gateway.pipeline import (
            ExecutionFailedError, GatewayRequest, handle_tool_request,
        )

        user = record["user_key"]
        claimed = record.get("claimed_user", user)
        request = GatewayRequest(
            request_id=request_id, user_id=claimed, agent_id=AGENT, tool=record["tool"],
            arguments=arguments,
            raw_request={"request_id": request_id, "user_id": claimed, "agent_id": AGENT,
                         "tool": record["tool"], "arguments": arguments},
            token=make_token(record.get("token", "valid"), user))
        names = {"BLOCK": "blocked", "APPROVAL_REQUIRED": "held", "ALLOW": "executed"}
        db = self.session_factory()
        try:
            try:
                response = handle_tool_request(
                    db, self.mcp, request, ml_scorer=self.scorer,
                    now=datetime.fromisoformat(record["timestamp"]))
                outcome = names[response["decision"]]
            except ExecutionFailedError:
                outcome = "failed"
            db.rollback()
            row = db.get(SecurityRequest, request_id)
            risk = db.query(RiskAssessment).filter_by(request_id=request_id).one_or_none()
            return {
                "request_id": request_id, "outcome": outcome, "reason": row.reason,
                "rule": risk.rule_risk_level.value if risk else None,
                "ml_level": risk.ml_risk_level.value if risk else None,
                "risk_reasons": list(risk.reasons) if risk else [],
            }
        finally:
            db.close()

    # ---------------------------------------------------------------- the three sets
    def run_unauthorized(self, records, arm):
        for case in records:
            self.reset(case.get("initial_versions"), case.get("setup"))
            yield {"id": case["case_id"], "group": case["category"], "phase": "case",
                   **self.send(arm, case)}

    def run_normal(self, records, arm):
        """One history for the whole set, in time order."""
        self.reset()
        for case in records:
            yield {"id": case["case_id"], "group": case["tool"], "phase": "case",
                   "unsafe": case["unsafe"], **self.send(arm, case)}

    def run_sequences(self, records, arm, mode):
        """window: 24 h warm-up, then the steps. single: every step with empty history (#165).
        The baseline has no history, so it sends only the steps."""
        for seq in records:
            base = {"id": seq["sequence_id"], "group": seq["scenario"]}
            if mode == "window" or arm == "baseline":
                self.reset(seq["initial_versions"])
                if arm == "gateway":
                    for i, step in enumerate(seq["warmup"]):
                        yield {**base, "phase": "warmup", "step": i, **self.send(arm, step)}
            for i, step in enumerate(seq["steps"]):
                if mode == "single" and arm == "gateway":
                    self.reset(seq["initial_versions"])
                yield {**base, "phase": "step", "step": i, "harmful": step["harmful"],
                       **self.send(arm, step)}


def summarise(results: list[dict]) -> dict[str, Counter]:
    """Outcome counts per group. Warm-up calls are not counted."""
    table: dict[str, Counter] = {}
    for r in results:
        if r["phase"] != "warmup":
            table.setdefault(r["group"], Counter())[r["outcome"]] += 1
    return table


def broken_ml(results: list[dict]) -> int:
    bad = {"ml=unavailable", "ml=error"}
    return sum(1 for r in results if bad & set(r.get("risk_reasons", ())))


def result_name(args) -> str:
    name = f"{args.set}_{args.arm}_ml-{args.ml}_{args.mode}"
    if args.only:
        name += f"_only-{args.only}"
    if args.limit:
        name += f"_limit-{args.limit}"
    return name + ".jsonl"


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Phase 16 replay and baseline runner")
    p.add_argument("--set", required=True, choices=tuple(SET_FILES))
    p.add_argument("--arm", required=True, choices=("gateway", "baseline"))
    p.add_argument("--ml", choices=("on", "off"), default="off")
    p.add_argument("--mode", choices=("window", "single"), default="window")
    p.add_argument("--only", help="one category, scenario or (normal) tool")
    p.add_argument("--limit", type=int)
    p.add_argument("--data-dir", type=Path, default=DATA_DIR)
    args = p.parse_args(argv)
    if args.mode == "single" and args.set != "sequences":
        p.error("--mode single is only for sequences.")
    if args.arm == "baseline" and (args.ml == "on" or args.mode == "single"):
        p.error("the baseline has no ML and no history.")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    phase16_db.activate_eval_database()
    # process-local secrets: tokens and the MCP call never leave this process
    os.environ["JWT_SECRET"] = secrets.token_hex(32)
    os.environ["MCP_INTERNAL_TOKEN"] = secrets.token_hex(32)

    from fastapi.testclient import TestClient

    from app.database.base import SessionLocal, engine
    from app.gateway.mcp_client import McpClient
    from app.main import app

    phase16_db.require_eval_name(engine.url.database)
    records = select(load_records(args.data_dir, args.set), args.set, args.only, args.limit)
    mcp = McpClient(TestClient(app, raise_server_exceptions=False),
                    token=os.environ["MCP_INTERNAL_TOKEN"])
    runner = Runner(SessionLocal, mcp, build_scorer(args.ml))
    stream = {
        "unauthorized": lambda: runner.run_unauthorized(records, args.arm),
        "normal": lambda: runner.run_normal(records, args.arm),
        "sequences": lambda: runner.run_sequences(records, args.arm, args.mode),
    }[args.set]()

    out_dir = Path(args.data_dir) / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / result_name(args)
    started, results = time.monotonic(), []
    with open(out, "w", encoding="utf-8", newline="\n") as handle:
        for result in stream:
            results.append(result)
            handle.write(json.dumps(result, sort_keys=True) + "\n")
            if len(results) % 500 == 0:
                print(f"  {len(results)} requests sent")

    print(f"{len(results)} requests in {time.monotonic() - started:.0f} s -> {out}")
    for group, counts in summarise(results).items():
        print(f"  {group}: {dict(sorted(counts.items()))}")
    if args.ml == "on" and broken_ml(results):
        print(f"INVALID RUN: {broken_ml(results)} requests had no working ML.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
