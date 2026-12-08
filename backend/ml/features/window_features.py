"""
Phase 13: the ONE pure feature function (decisions.md #112, #120).

No DB, no clock, no randomness. Training, evaluation and (later) live scoring all call
compute_features(), so there is no train/serve skew. Window = the last N = 5 events of ONE
identity (#55), including the current event. Rolling counts use (t-10m, t] and (t-60m, t].
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Sequence

from app.database.enums import Environment, EventOutcome

WINDOW_N = 5
SHORT_SPAN = timedelta(minutes=10)
LONG_SPAN = timedelta(minutes=60)
READ_TOOLS = frozenset({"get_logs", "get_metrics"})
STATE_TOOLS = frozenset({"restart_service", "deploy_service", "rollback_deployment"})

FEATURE_NAMES = (
    "requests_10m",
    "requests_60m",
    "state_changes_60m",
    "restarts_10m",
    "production_share_w5",
    "off_hours_flag",
    "off_hours_count_w5",
    "distinct_services_60m",
    "blocked_count_w5",
    "failed_count_w5",
    "n_reads_w5",
    "n_restart_w5",
    "n_deploy_w5",
    "n_rollback_w5",
    "n_tool_switches_w5",
    "n_service_switches_w5",
    "mean_gap_seconds_w5",
    "version_change_delta",
    "version_delta_max_w5",
)
VERSION_FEATURES = ("version_change_delta", "version_delta_max_w5")


def feature_columns(include_version: bool = True) -> list[str]:
    """Model feature columns. window_len is NOT a feature. include_version=False drops BOTH
    version columns (the #117 ablation)."""
    return [n for n in FEATURE_NAMES if include_version or n not in VERSION_FEATURES]


@dataclass(frozen=True)
class FeatureEvent:
    user_key: str
    service_key: tuple[str, Environment]  # (service_name, environment) = one services row
    tool_name: str
    outcome: EventOutcome
    timestamp: datetime  # timezone-aware
    off_hours: bool  # the stored off_hours_flag (computed with is_off_hours, #67)
    version_before: int | None = None
    version_after: int | None = None

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("FeatureEvent.timestamp must be timezone-aware.")


def _delta(e: FeatureEvent) -> int:
    if e.version_before is None or e.version_after is None:
        return 0
    return abs(e.version_after - e.version_before)


def compute_features(history: Sequence[FeatureEvent], current: FeatureEvent) -> dict:
    """Features for `current`. `history` = the SAME identity's earlier events, oldest first.
    Only the newest history item is checked (same user, not newer than current)."""
    if history:
        last = history[-1]
        if last.user_key != current.user_key:
            raise ValueError("history belongs to a different identity.")
        if last.timestamp > current.timestamp:
            raise ValueError("history is newer than the current event.")
    t = current.timestamp

    window = list(history[-(WINDOW_N - 1):]) + [current]
    n = len(window)

    recent = [current]
    for e in reversed(history):
        if e.timestamp <= t - LONG_SPAN:
            break
        recent.append(e)
    requests_10m = restarts_10m = state_changes_60m = 0
    rows_60m = set()
    for e in recent:
        rows_60m.add(e.service_key)
        if e.tool_name in STATE_TOOLS:
            state_changes_60m += 1
        if t - e.timestamp < SHORT_SPAN:
            requests_10m += 1
            if e.tool_name == "restart_service":
                restarts_10m += 1

    prod = sum(1 for e in window if e.service_key[1] == Environment.PRODUCTION)
    gap = (window[-1].timestamp - window[0].timestamp).total_seconds() / (n - 1) if n > 1 else 0.0
    return {
        "window_len": n,
        "requests_10m": requests_10m,
        "requests_60m": len(recent),
        "state_changes_60m": state_changes_60m,
        "restarts_10m": restarts_10m,
        "production_share_w5": round(prod / n, 6),
        "off_hours_flag": int(current.off_hours),
        "off_hours_count_w5": sum(1 for e in window if e.off_hours),
        "distinct_services_60m": len(rows_60m),
        "blocked_count_w5": sum(1 for e in window if e.outcome == EventOutcome.BLOCKED),
        "failed_count_w5": sum(1 for e in window if e.outcome == EventOutcome.FAILED),
        "n_reads_w5": sum(1 for e in window if e.tool_name in READ_TOOLS),
        "n_restart_w5": sum(1 for e in window if e.tool_name == "restart_service"),
        "n_deploy_w5": sum(1 for e in window if e.tool_name == "deploy_service"),
        "n_rollback_w5": sum(1 for e in window if e.tool_name == "rollback_deployment"),
        "n_tool_switches_w5": sum(1 for a, b in zip(window, window[1:]) if a.tool_name != b.tool_name),
        "n_service_switches_w5": sum(1 for a, b in zip(window, window[1:]) if a.service_key != b.service_key),
        "mean_gap_seconds_w5": round(gap, 6),
        "version_change_delta": _delta(current),
        "version_delta_max_w5": max(_delta(e) for e in window),
    }


def features_for_all(events: Sequence[FeatureEvent]) -> list[dict]:
    """Features for every event, aligned with the input order. Each identity gets its own
    timeline; every identity's events must already be in time order."""
    by_user: dict[str, list[int]] = {}
    for idx, e in enumerate(events):
        by_user.setdefault(e.user_key, []).append(idx)
    out: list[dict | None] = [None] * len(events)
    for idxs in by_user.values():
        timeline = [events[i] for i in idxs]
        for a, b in zip(timeline, timeline[1:]):
            if b.timestamp < a.timestamp:
                raise ValueError(f"events of {a.user_key!r} are not in time order.")
        for pos, i in enumerate(idxs):
            out[i] = compute_features(timeline[:pos], timeline[pos])
    return out  # type: ignore[return-value]
