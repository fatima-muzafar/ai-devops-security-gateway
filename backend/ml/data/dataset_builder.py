"""
Phase 13 Stage 1: build the held-out NORMAL set and the labelled ANOMALY set as CSV files
(decisions.md #111, #113, #118, #119, #122). No DB, no clock. Nothing is written to the DB.

    python -m ml.data.dataset_builder --seed 43 --anchor 2026-10-11T00:00:00+00:00 --days 30

Writes heldout_normal_features.csv, anomalies_features.csv and manifest.json. Run from the
backend/ folder (like the Phase 10 generator).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.database.behavior import is_off_hours
from app.database.seed import SEED_SERVICES, SEED_USERS
from ml.data.generator import Identity, PlannedEvent, Policy, Row, plan_normal_events
from ml.data.scenarios import Episode, build_episodes
from ml.features.window_features import FEATURE_NAMES, FeatureEvent, compute_features, features_for_all

IDENTITIES = [Identity(u, r) for u, r in SEED_USERS]
ROWS = [Row((n, e), o) for n, e, o in SEED_SERVICES]

DEFAULT_OUT = Path(__file__).resolve().parent / "generated"
NORMAL_FILE = "heldout_normal_features.csv"
ANOMALY_FILE = "anomalies_features.csv"
MANIFEST_FILE = "manifest.json"

META_COLUMNS = (
    "sequence_id",
    "scenario",
    "label_group",
    "step_index",
    "user_key",
    "timestamp",
    "tool",
    "service_name",
    "environment",
    "outcome",
)
CSV_COLUMNS = META_COLUMNS + ("window_len",) + FEATURE_NAMES


@dataclass
class DatasetBuild:
    normal_rows: list[dict]
    anomaly_rows: list[dict]
    episodes: list[Episode]


def to_feature_event(ev: PlannedEvent) -> FeatureEvent:
    return FeatureEvent(
        user_key=ev.user_key,
        service_key=ev.service_key,
        tool_name=ev.tool_name,
        outcome=ev.outcome,
        timestamp=ev.timestamp,
        off_hours=is_off_hours(ev.timestamp),  # the #67 function, never re-implemented
        version_before=ev.version_before,
        version_after=ev.version_after,
    )


def _row(sequence_id: str, scenario: str, group: str, step, ev: PlannedEvent, feats: dict) -> dict:
    return {
        "sequence_id": sequence_id,
        "scenario": scenario,
        "label_group": group,
        "step_index": step,
        "user_key": ev.user_key,
        "timestamp": ev.timestamp.astimezone(timezone.utc).isoformat(),
        "tool": ev.tool_name,
        "service_name": ev.service_key[0],
        "environment": ev.service_key[1].value,
        "outcome": ev.outcome.value,
        **feats,
    }


def build_dataset(
    *,
    seed: int,
    anchor: datetime,
    days: int,
    identities: list[Identity] | None = None,
    rows: list[Row] | None = None,
    policy: Policy | None = None,
) -> DatasetBuild:
    identities = IDENTITIES if identities is None else identities
    rows = ROWS if rows is None else rows

    normal = plan_normal_events(identities, rows, seed=seed, anchor=anchor, days=days, policy=policy)
    normal_fe = [to_feature_event(e) for e in normal]
    normal_feats = features_for_all(normal_fe)
    normal_rows = [_row("", "normal", "normal", "", e, f) for e, f in zip(normal, normal_feats)]

    context: dict[str, list[FeatureEvent]] = {}
    for fe in normal_fe:
        context.setdefault(fe.user_key, []).append(fe)

    episodes = build_episodes(identities, rows, normal, seed=seed, anchor=anchor, days=days, policy=policy)
    anomaly_rows: list[dict] = []
    for ep in episodes:
        efe = [to_feature_event(e) for e in ep.events]
        ctx_events = context.get(ep.user_key, [])
        # normal events STRICTLY before the episode's first event (#122)
        idx = bisect_left([c.timestamp for c in ctx_events], efe[0].timestamp)
        before = ctx_events[:idx]
        for step, cur in enumerate(efe):
            feats = compute_features(before + efe[:step], cur)
            anomaly_rows.append(_row(ep.sequence_id, ep.scenario, ep.label_group, step, ep.events[step], feats))
    return DatasetBuild(normal_rows, anomaly_rows, episodes)


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _write_csv(path: Path, rows: list[dict]) -> str:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_outputs(build: DatasetBuild, out_dir: Path, *, seed: int, anchor: datetime, days: int) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        NORMAL_FILE: _write_csv(out_dir / NORMAL_FILE, build.normal_rows),
        ANOMALY_FILE: _write_csv(out_dir / ANOMALY_FILE, build.anomaly_rows),
    }
    episodes_per: dict[str, int] = {}
    rows_per: dict[str, int] = {}
    for ep in build.episodes:
        episodes_per[ep.scenario] = episodes_per.get(ep.scenario, 0) + 1
        rows_per[ep.scenario] = rows_per.get(ep.scenario, 0) + len(ep.events)
    manifest = {
        "seed": seed,
        "anchor": anchor.isoformat(),
        "days": days,
        "git_commit": _git_commit(),
        "feature_columns": list(FEATURE_NAMES),
        "rows": {"heldout_normal": len(build.normal_rows), "anomalies": len(build.anomaly_rows)},
        "episodes_per_scenario": episodes_per,
        "rows_per_scenario": rows_per,
        "files_sha256": files,
    }
    (out_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build the Phase 13 held-out normal + anomaly feature files.")
    p.add_argument("--seed", type=int, default=43)
    p.add_argument("--anchor", required=True, help="ISO-8601 with offset, e.g. 2026-10-11T00:00:00+00:00")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args(argv)
    try:
        args.anchor = datetime.fromisoformat(args.anchor)
    except ValueError:
        p.error(f"--anchor is not an ISO-8601 datetime: {args.anchor!r}")
    if args.anchor.tzinfo is None or args.anchor.utcoffset() is None:
        p.error("--anchor must include a UTC offset (it never defaults to 'now').")
    if args.days < 2:
        p.error("--days must be >= 2.")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    build = build_dataset(seed=args.seed, anchor=args.anchor, days=args.days)
    manifest = write_outputs(build, args.out, seed=args.seed, anchor=args.anchor, days=args.days)
    print(f"Wrote {args.out}")
    print(f"  held-out normal rows: {manifest['rows']['heldout_normal']}")
    print(f"  anomaly rows:         {manifest['rows']['anomalies']}")
    for name, n in manifest["episodes_per_scenario"].items():
        print(f"  {name}: {n} episodes, {manifest['rows_per_scenario'][name]} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
