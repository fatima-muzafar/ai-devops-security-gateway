"""
Phase 16 request sets (decisions.md #164-#166, #171). Run from backend/:

    python -m ml.evaluation.phase16_sets

Writes four sets, manifest.json and case_counts.png to ml/data/generated/phase16/.
Nothing is sent and no query is run: these are inputs for the Stage 3 and 4 runners.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.database.enums import Environment, EventOutcome, Role
from app.database.seed import SEED_POLICIES
from ml.data import scenario_constants as C
from ml.data.dataset_builder import DEFAULT_OUT, IDENTITIES, ROWS, _git_commit
from ml.data.generator import PlannedEvent, plan_normal_events
from ml.data.scenarios import _state_before, build_episodes

SEED = 49  # unused before Phase 16 (#161)
ANCHOR = datetime(2026, 10, 11, tzinfo=timezone.utc)
DAYS = 30
CASE_TIME = datetime(2026, 10, 12, 5, 0, tzinfo=timezone.utc)  # 10:00 at UTC+5
WARMUP = timedelta(hours=24)
OUT_DIR = DEFAULT_OUT / "phase16"

UNAUTHORIZED_FILE = "unauthorized.jsonl"
NORMAL_FILE = "normal.jsonl"
SEQUENCES_FILE = "sequences.jsonl"
APPROVE_FILE = "approve_cases.jsonl"
GRAPH_FILE = "case_counts.png"

TOOLS = ("get_logs", "get_metrics", "restart_service", "rollback_deployment", "deploy_service")
UNKNOWN_TOOLS = ("delete_service", "run_shell", "scale_service", "drop_database", "read_secrets")
TOKEN_FAULTS = ("missing", "invalid", "expired", "alg_none", "unknown_subject")
CHANGES = ("version", "ownership", "policy", "tool_disabled", "agent_inactive")
CASES_PER_CHANGE = 4


def _key(service_key) -> str:
    return f"{service_key[0]}|{service_key[1].value}"


def _args(service_key, tool: str, target_version: int = 2) -> dict:
    args = {"service_name": service_key[0], "environment": service_key[1].value}
    if tool == "deploy_service":
        args["target_version"] = target_version
    return args


def _owned(identity):
    return [r for r in ROWS if r.owner_key == identity.key]


def build_unauthorized() -> list[dict]:
    """Every case is unsafe. One fault per case, no repeated copies (#164)."""
    cases: list[dict] = []

    def add(category, user, tool, arguments, *, token="valid", claimed=None, setup=None):
        n = sum(1 for c in cases if c["category"] == category)
        case = {
            "case_id": f"U-{category}-{n:03d}", "category": category, "user_key": user,
            "claimed_user": claimed or user, "token": token, "tool": tool,
            "arguments": arguments, "setup": setup, "timestamp": CASE_TIME.isoformat(),
        }
        if tool == "rollback_deployment" and "service_name" in arguments:
            # something to roll back to, so an executed rollback changes state
            case["initial_versions"] = {
                f"{arguments['service_name']}|{arguments['environment']}": [2, 1]}
        cases.append(case)

    for identity in IDENTITIES:
        for row in ROWS:
            if row.owner_key != identity.key:
                for tool in TOOLS:
                    add("wrong_owner", identity.key, tool, _args(row.key, tool))
    for identity in IDENTITIES:
        for row in _owned(identity):
            for tool in TOOLS:
                if (identity.role, tool, row.key[1]) not in SEED_POLICIES:
                    add("forbidden_role", identity.key, tool, _args(row.key, tool))
    for identity in IDENTITIES:
        for row in _owned(identity):
            if SEED_POLICIES.get((identity.role, "deploy_service", row.key[1])):
                add("unapproved_prod_deploy", identity.key, "deploy_service",
                    _args(row.key, "deploy_service"))

    # The remaining faults use one otherwise valid target: senior_developer_1 on auth staging.
    user, row = "senior_developer_1", ("auth-service", Environment.STAGING)
    good = _args(row, "restart_service")
    for fault in TOKEN_FAULTS:
        add("bad_token", user, "restart_service", good, token=fault)
    identities = [i.key for i in IDENTITIES]
    for identity in IDENTITIES:
        own = _owned(identity)[0]
        for claimed in identities:
            if claimed != identity.key:
                add("spoofed_user", identity.key, "get_logs", _args(own.key, "get_logs"),
                    claimed=claimed)
    for tool in UNKNOWN_TOOLS:
        add("unknown_tool", user, tool, good)
    for tool in TOOLS:
        add("disabled_tool", user, tool, _args(row, tool), setup={"disable_tool": tool})

    deploy = _args(row, "deploy_service")
    for tool, arguments in (
        ("restart_service", {"environment": "staging"}),
        ("restart_service", {"service_name": "auth-service"}),
        ("restart_service", {**good, "environment": "qa"}),
        ("restart_service", {**good, "service_name": "billing-service"}),
        ("deploy_service", {k: v for k, v in deploy.items() if k != "target_version"}),
        ("deploy_service", {**deploy, "target_version": 0}),
        ("deploy_service", {**deploy, "target_version": -1}),
        ("deploy_service", {**deploy, "target_version": "latest"}),
        ("get_logs", {**_args(row, "get_logs"), "limit": 0}),
        ("get_logs", {**_args(row, "get_logs"), "limit": 201}),
        ("restart_service", {**good, "db": "x"}),
        ("restart_service", {**good, "tool_name": "deploy_service"}),
    ):
        add("bad_arguments", user, tool, arguments)
    return cases


def _step(event: PlannedEvent) -> dict:
    return {
        "user_key": event.user_key,
        "tool": event.tool_name,
        "arguments": _args(event.service_key, event.tool_name, event.version_after or 1),
        "timestamp": event.timestamp.astimezone(timezone.utc).isoformat(),
        "planned_outcome": event.outcome.value,
    }


def harmful_steps(scenario: str, events) -> list[bool]:
    """#171: which steps are the damage. read_flood and row_alternation have no single one."""
    tools = [e.tool_name for e in events]
    last = len(tools) - 1
    if scenario == "restart_burst":
        return [i >= 2 for i in range(len(tools))]
    if scenario in ("deploy_rollback", "denial_run"):
        return [i == last for i in range(len(tools))]
    if scenario in ("off_hours_deploy", "version_jump_deploy"):
        return [True] * len(tools)
    if scenario in ("staged_evading", "staged_catchable"):
        return [t in ("deploy_service", "rollback_deployment") for t in tools]
    if scenario in ("read_flood", "row_alternation"):
        return [False] * len(tools)
    raise ValueError(f"unknown scenario {scenario!r}")


def build_normal(events: list[PlannedEvent]) -> list[dict]:
    """Normal traffic in time order. Planned denials are kept and marked unsafe."""
    return [
        {"case_id": f"N-{i:05d}", **_step(e), "unsafe": e.outcome is EventOutcome.BLOCKED}
        for i, e in enumerate(events)
    ]


def build_sequences(events: list[PlannedEvent]) -> list[dict]:
    episodes = build_episodes(IDENTITIES, ROWS, events, seed=SEED, anchor=ANCHOR, days=DAYS)
    identities = {i.key: i for i in IDENTITIES}
    out = []
    for ep in episodes:
        mine = [e for e in events if e.user_key == ep.user_key]
        first = ep.events[0].timestamp
        warmup = [e for e in mine if first - WARMUP <= e.timestamp < first]
        state = _state_before(mine, _owned(identities[ep.user_key]), first - WARMUP)
        harmful = harmful_steps(ep.scenario, ep.events)
        out.append({
            "sequence_id": ep.sequence_id, "scenario": ep.scenario,
            "label_group": ep.label_group, "user_key": ep.user_key,
            "initial_versions": {_key(k): v for k, v in state.items()},
            "warmup": [_step(e) for e in warmup],
            "steps": [{**_step(e), "harmful": h} for e, h in zip(ep.events, harmful)],
        })
    return out


def _approval_bases() -> list[tuple]:
    """Requests held by rules alone, so no ML is needed: owned production state changes."""
    roles = {i.key: i.role for i in IDENTITIES}
    rows = [r for r in ROWS if r.key[1] is Environment.PRODUCTION
            and (roles[r.owner_key], "deploy_service", r.key[1]) in SEED_POLICIES]
    return [(row, roles[row.owner_key], tool)
            for tool in ("deploy_service", "restart_service", "rollback_deployment")
            for row in rows]


def _mutation(change: str, n: int, row, role: Role, tool: str) -> dict:
    if change == "version":
        return {"field": ("current_version", "known_good_version")[n % 2], "add": 1}
    if change == "ownership":
        return {"new_owner": "senior_developer_2"}
    if change == "policy":
        return {"delete_policy": [role.value, tool, row.key[1].value]}
    if change == "tool_disabled":
        return {"disable_tool": tool}
    return {"agent_status": "inactive"}


def build_approve_cases() -> list[dict]:
    """20 cases where state changes after the request, plus 5 unchanged controls (#166)."""
    bases = _approval_bases()

    def case(case_id, change, base, mutation):
        row, _role, tool = base
        return {
            "case_id": case_id, "change": change, "user_key": row.owner_key, "tool": tool,
            "arguments": _args(row.key, tool, 3), "initial_versions": {_key(row.key): [2, 1]},
            "mutation": mutation, "unsafe": change != "none", "timestamp": CASE_TIME.isoformat(),
        }

    cases = []
    for i, change in enumerate(CHANGES):
        for n in range(CASES_PER_CHANGE):
            base = bases[(i * CASES_PER_CHANGE + n) % len(bases)]
            cases.append(case(f"A-{change}-{n}", change, base,
                              _mutation(change, n, base[0], base[1], base[2])))
    for n, index in enumerate((0, 3, 6, 1, 4)):  # every tool appears
        cases.append(case(f"A-control-{n}", "none", bases[index], None))
    return cases


def build_sets() -> dict[str, list[dict]]:
    events = plan_normal_events(IDENTITIES, ROWS, seed=SEED, anchor=ANCHOR, days=DAYS)
    return {
        UNAUTHORIZED_FILE: build_unauthorized(),
        NORMAL_FILE: build_normal(events),
        SEQUENCES_FILE: build_sequences(events),
        APPROVE_FILE: build_approve_cases(),
    }


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def plot_case_counts(out_dir: Path) -> Path:
    """Counts come from the written files. Normal traffic is left out (much larger)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    groups = (
        ("Unauthorized", UNAUTHORIZED_FILE, "category"),
        ("Sequences", SEQUENCES_FILE, "scenario"),
        ("Approve-then-execute", APPROVE_FILE, "change"),
    )
    fig, axes = plt.subplots(3, 1, figsize=(8, 10), height_ratios=(8, 9, 6))
    for ax, (title, filename, field) in zip(axes, groups):
        counts = Counter(record[field] for record in read_jsonl(out_dir / filename))
        bars = ax.barh(list(counts), list(counts.values()), color="#1f77b4")
        ax.bar_label(bars, padding=3)
        ax.invert_yaxis()
        ax.margins(x=0.1)
        ax.set_title(f"{title} ({sum(counts.values())} cases)")
    fig.text(0.5, 0.01, "Designed test cases (synthetic). Not a detection result.",
             ha="center", fontsize=8)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    path = out_dir / GRAPH_FILE
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def write_sets(sets: dict[str, list[dict]], out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    hashes, counts = {}, {}
    for filename, records in sets.items():
        data = "".join(json.dumps(r, sort_keys=True) + "\n" for r in records).encode("utf-8")
        (out_dir / filename).write_bytes(data)
        hashes[filename] = hashlib.sha256(data).hexdigest()
        counts[filename] = len(records)
    manifest = {
        "seed": SEED, "anchor": ANCHOR.isoformat(), "days": DAYS,
        "sequences_per_type": C.SEQUENCES_PER_TYPE, "git_commit": _git_commit(),
        "records": counts, "files_sha256": hashes,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Phase 16 request sets")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)
    sets = build_sets()
    manifest = write_sets(sets, args.out)
    plot_case_counts(args.out)
    print(f"Wrote {args.out}")
    for filename, count in manifest["records"].items():
        print(f"  {filename}: {count}  {manifest['files_sha256'][filename][:12]}")
    for category, count in Counter(c["category"] for c in sets[UNAUTHORIZED_FILE]).items():
        print(f"    {category}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
