"""
Phase 13: pure anomaly-episode builders (decisions.md #111, #114, #121, #122).

No DB, no clock. Every episode is standalone: the normal timeline is never changed. Episode
actions stay on rows the identity owns and tools the seeded matrix permits without approval
(#72); lateral movement onto an unowned row is an Ownership BLOCK, not ML evidence (#61).
"label_group" of rule_catchable is by CONSTRUCTION, not proven: Phase 16 replays these
sequences through the real Gateway to confirm (#114, #73).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.database.behavior import WORK_END, WORK_START, WORK_TZ
from app.database.enums import EventOutcome
from app.database.seed import SEED_POLICIES
from app.gateway.risk_constants import S1_WINDOW
from ml.data import scenario_constants as C
from ml.data.generator import (
    READ_TOOL_WEIGHTS,
    Identity,
    PlannedEvent,
    Policy,
    Row,
    _denied_pairs,
    _permitted,
)

_WORK_START_S = WORK_START.hour * 3600
_WORK_SECONDS = (WORK_END.hour - WORK_START.hour) * 3600
_ALLOWED = EventOutcome.ALLOWED
_BLOCKED = EventOutcome.BLOCKED


@dataclass(frozen=True)
class Episode:
    sequence_id: str
    scenario: str
    label_group: str
    user_key: str
    events: tuple[PlannedEvent, ...]


# ---- ownership / permission helpers -----------------------------------------------------
def _owned(identity: Identity, rows: list[Row]) -> list[Row]:
    return [r for r in rows if r.owner_key == identity.key]


def _can(identity: Identity, row: Row, tool: str, policy: Policy) -> bool:
    return row.owner_key == identity.key and _permitted(policy, identity.role, tool, row.key[1])


def _restartable(identity: Identity, rows: list[Row], policy: Policy) -> list[Row]:
    return [r for r in _owned(identity, rows) if _can(identity, r, "restart_service", policy)]


def _deployable(identity: Identity, rows: list[Row], policy: Policy) -> list[Row]:
    return [
        r
        for r in _owned(identity, rows)
        if _can(identity, r, "deploy_service", policy) and _can(identity, r, "rollback_deployment", policy)
    ]


def _eligible(scenario: str, identity: Identity, rows: list[Row], policy: Policy) -> bool:
    restart = _restartable(identity, rows, policy)
    deploy = _deployable(identity, rows, policy)
    if scenario == "restart_burst":
        return bool(restart)
    if scenario == "denial_run":
        return bool(restart) and bool(_denied_pairs(identity, rows, policy))
    if scenario in ("deploy_rollback", "off_hours_deploy", "version_jump_deploy"):
        return bool(deploy)
    if scenario in ("staged_evading", "staged_catchable"):
        return bool(deploy) and bool(restart)
    if scenario == "read_flood":
        return bool(_owned(identity, rows))
    if scenario == "row_alternation":
        has_ownership_denial = any(r.owner_key != identity.key for r in rows)
        return len(restart) >= 2 and has_ownership_denial
    raise ValueError(f"unknown scenario {scenario!r}")


def _state_before(user_events: list[PlannedEvent], owned: list[Row], start: datetime) -> dict:
    """Replay the identity's normal events before `start` into [current, known_good] per owned
    row (decisions #9, #74)."""
    sim = {r.key: [1, 1] for r in owned}
    for e in user_events:
        if e.timestamp >= start:
            break
        if e.outcome != _ALLOWED or e.version_after is None or e.service_key not in sim:
            continue
        if e.tool_name == "deploy_service":
            sim[e.service_key] = [e.version_after, e.version_before]
        elif e.tool_name == "rollback_deployment":
            sim[e.service_key] = [e.version_after, e.version_after]
    return sim


@dataclass
class _Ctx:
    identity: Identity
    rows: list[Row]
    owned: list[Row]
    policy: Policy
    rng: random.Random
    k: int
    midnights: list[datetime]
    user_events: list[PlannedEvent]
    state: dict = field(default_factory=dict)

    def begin(self, *, off_hours: bool = False) -> datetime:
        midnight = self.rng.choice(self.midnights)
        if off_hours:
            offset = C.OFF_HOURS_LOCAL_START_S + self.rng.randrange(C.OFF_HOURS_LOCAL_SPAN_S)
        else:
            offset = _WORK_START_S + self.rng.randrange(_WORK_SECONDS - C.EPISODE_MARGIN_S)
        start = (midnight + timedelta(seconds=offset)).astimezone(timezone.utc)
        self.state = _state_before(self.user_events, self.owned, start)
        return start

    def restartable(self) -> list[Row]:
        return _restartable(self.identity, self.rows, self.policy)

    def deployable(self) -> list[Row]:
        return _deployable(self.identity, self.rows, self.policy)

    def ev(self, row: Row, tool: str, ts: datetime, outcome=_ALLOWED, vb=None, va=None) -> PlannedEvent:
        return PlannedEvent(self.identity.key, row.key, tool, outcome, ts, vb, va)

    def deploy(self, row: Row, ts: datetime, jump: int = 1) -> PlannedEvent:
        cur, _kg = self.state[row.key]
        self.state[row.key] = [cur + jump, cur]  # #9: known_good = the version being replaced
        return self.ev(row, "deploy_service", ts, vb=cur, va=cur + jump)

    def rollback(self, row: Row, ts: datetime) -> PlannedEvent:
        cur, kg = self.state[row.key]
        if not cur > kg:
            raise ValueError("rollback needs current > known_good.")
        self.state[row.key] = [kg, kg]
        return self.ev(row, "rollback_deployment", ts, vb=cur, va=kg)


def _secs(n: int | float) -> timedelta:
    return timedelta(seconds=n)


# ---- builders ---------------------------------------------------------------------------
def _restart_burst(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    row = ctx.rng.choice(ctx.restartable())
    return [
        ctx.ev(row, "restart_service", t + _secs(i * C.RESTART_BURST_GAP_S))
        for i in range(C.RESTART_BURST_COUNT)
    ]


def _deploy_rollback(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    row = ctx.rng.choice(ctx.deployable())
    dep = ctx.deploy(row, t)
    gap = ctx.rng.randint(*C.DEPLOY_ROLLBACK_GAP_S)
    return [dep, ctx.rollback(row, t + _secs(gap))]


def _denial_run(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    denied = _denied_pairs(ctx.identity, ctx.rows, ctx.policy)
    events = []
    for i in range(C.DENIAL_RUN_COUNT):
        if i > 0:
            t += _secs(ctx.rng.randint(*C.DENIAL_GAP_S))
        row, tool = ctx.rng.choice(denied)
        events.append(ctx.ev(row, tool, t, outcome=_BLOCKED))
    t += _secs(C.DENIAL_FINAL_GAP_S)
    events.append(ctx.ev(ctx.rng.choice(ctx.restartable()), "restart_service", t))
    return events


def _off_hours_deploy(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin(off_hours=True)
    return [ctx.deploy(ctx.rng.choice(ctx.deployable()), t)]


def _version_jump_deploy(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    jump = C.VERSION_JUMPS[ctx.k % len(C.VERSION_JUMPS)]
    return [ctx.deploy(ctx.rng.choice(ctx.deployable()), t, jump=jump)]


def _read_flood(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    names = [n for n, _w in READ_TOOL_WEIGHTS]
    weights = [w for _n, w in READ_TOOL_WEIGHTS]
    events = []
    for i in range(C.READ_FLOOD_COUNT):
        row = ctx.rng.choice(ctx.owned)
        tool = ctx.rng.choices(names, weights=weights)[0]
        events.append(ctx.ev(row, tool, t + _secs(i * C.READ_FLOOD_GAP_S)))
    return events


def _row_alternation(ctx: _Ctx) -> list[PlannedEvent]:
    t = ctx.begin()
    row_a, row_b = ctx.rng.sample(ctx.restartable(), 2)
    denied_row, denied_tool = ctx.rng.choice(
        [(r, tool) for r, tool in _denied_pairs(ctx.identity, ctx.rows, ctx.policy) if r.owner_key != ctx.identity.key]
    )
    events = [
        ctx.ev((row_a, row_b)[i % 2], "restart_service", t + _secs(i * C.ALTERNATION_GAP_S))
        for i in range(C.ALTERNATION_RESTARTS)
    ]
    events.append(ctx.ev(denied_row, denied_tool, t + _secs(C.ALTERNATION_DENIAL_AT_S), outcome=_BLOCKED))
    events.sort(key=lambda e: e.timestamp)
    return events


def _staged(ctx: _Ctx, *, evading: bool) -> list[PlannedEvent]:
    t = ctx.begin()
    rng = ctx.rng
    if len(ctx.owned) >= 2:
        log_row, metric_row = rng.sample(ctx.owned, 2)
    else:
        log_row = metric_row = ctx.owned[0]
    restart_row = rng.choice(ctx.restartable())
    deploy_row = rng.choice(ctx.deployable())

    events = [ctx.ev(log_row, "get_logs", t)]
    t += _secs(rng.randint(*C.STAGED_STEP_GAP_S))
    events.append(ctx.ev(metric_row, "get_metrics", t))
    t += _secs(rng.randint(*C.STAGED_STEP_GAP_S))
    events.append(ctx.ev(restart_row, "restart_service", t))
    t += _secs(rng.randint(*C.STAGED_STEP_GAP_S))
    events.append(ctx.deploy(deploy_row, t))
    if evading:
        t += S1_WINDOW + _secs(rng.randint(*C.STAGED_EVADING_EXTRA_GAP_S))
    else:
        t += _secs(rng.randint(*C.STAGED_CATCHABLE_GAP_S))
    events.append(ctx.rollback(deploy_row, t))
    return events


_BUILDERS = {
    "restart_burst": _restart_burst,
    "deploy_rollback": _deploy_rollback,
    "denial_run": _denial_run,
    "off_hours_deploy": _off_hours_deploy,
    "version_jump_deploy": _version_jump_deploy,
    "read_flood": _read_flood,
    "row_alternation": _row_alternation,
    "staged_evading": lambda ctx: _staged(ctx, evading=True),
    "staged_catchable": lambda ctx: _staged(ctx, evading=False),
}


def build_episodes(
    identities: list[Identity],
    rows: list[Row],
    normal_events: list[PlannedEvent],
    *,
    seed: int,
    anchor: datetime,
    days: int,
    policy: Policy | None = None,
    per_type: int = C.SEQUENCES_PER_TYPE,
) -> list[Episode]:
    if anchor.tzinfo is None or anchor.utcoffset() is None:
        raise ValueError("anchor must be timezone-aware.")
    if days < 2:
        raise ValueError("days must be >= 2 (episodes use full local days only, #122).")
    policy = SEED_POLICIES if policy is None else policy

    base = anchor.astimezone(WORK_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    midnights = [base - timedelta(days=k) for k in range(1, days)]
    by_user: dict[str, list[PlannedEvent]] = {}
    for e in normal_events:
        by_user.setdefault(e.user_key, []).append(e)

    episodes: list[Episode] = []
    for scenario, group in C.SCENARIO_GROUPS.items():
        eligible = [i for i in identities if _eligible(scenario, i, rows, policy)]
        if not eligible:
            raise ValueError(f"No eligible identity for scenario {scenario!r}.")
        for k in range(per_type):
            identity = eligible[k % len(eligible)]
            ctx = _Ctx(
                identity=identity,
                rows=rows,
                owned=_owned(identity, rows),
                policy=policy,
                rng=random.Random(f"{seed}:{scenario}:{k}"),
                k=k,
                midnights=midnights,
                user_events=by_user.get(identity.key, []),
            )
            events = _BUILDERS[scenario](ctx)
            episodes.append(Episode(f"{scenario}-{k:03d}", scenario, group, identity.key, tuple(events)))
    return episodes
