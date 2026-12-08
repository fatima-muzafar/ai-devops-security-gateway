"""
Phase 13 Stage 2: export the TRAINING feature file from the DB (decisions.md #65, #118, #123).

    python -m ml.data.train_export [--out DIR]      (run from backend/)

Reads behavior_events rows with source='synthetic' of the four seeded users and writes
train_features.csv with the SAME feature code as Stage 1. READ ONLY: nothing is written to the DB.
The CSV hash goes into manifest.json (merged with the Stage 1 manifest if it exists).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.database.enums import EventSource
from app.database.models import BehaviorEvent, Service, Tool, User
from app.database.seed import SEED_USERS
from ml.data.dataset_builder import DEFAULT_OUT, MANIFEST_FILE, _git_commit, _row, _write_csv
from ml.features.window_features import FeatureEvent, features_for_all

TRAIN_FILE = "train_features.csv"
DEFAULT_USERS = [u for u, _role in SEED_USERS]


def load_training_events(db: Session, usernames: list[str] | None = None) -> list[FeatureEvent]:
    names = list(DEFAULT_USERS if usernames is None else usernames)
    found = {u for (u,) in db.query(User.username).filter(User.username.in_(names))}
    missing = sorted(set(names) - found)
    if missing:
        raise ValueError(f"Unknown usernames: {missing}")
    q = (
        db.query(BehaviorEvent, User.username, Service.service_name, Tool.tool_name)
        .join(User, User.id == BehaviorEvent.identity_id)
        .join(Service, Service.id == BehaviorEvent.service_id)
        .join(Tool, Tool.id == BehaviorEvent.tool_id)
        .filter(BehaviorEvent.source == EventSource.SYNTHETIC, User.username.in_(names))
        .order_by(BehaviorEvent.timestamp, BehaviorEvent.id)
    )
    return [
        FeatureEvent(
            user_key=username,
            service_key=(service_name, ev.environment),
            tool_name=tool_name,
            outcome=ev.outcome,
            timestamp=ev.timestamp,
            off_hours=ev.off_hours_flag,  # the stored flag, never recomputed (#67)
            version_before=ev.version_before,
            version_after=ev.version_after,
        )
        for ev, username, service_name, tool_name in q.all()
    ]


def build_train_rows(events: list[FeatureEvent]) -> list[dict]:
    if not events:
        raise RuntimeError("No synthetic behavior_events rows found (run the Phase 10 generator first).")
    feats = features_for_all(events)
    return [_row("", "normal", "normal", "", e, f) for e, f in zip(events, feats)]


def export_train(db: Session, out_dir: Path, usernames: list[str] | None = None) -> dict:
    events = load_training_events(db, usernames)
    rows = build_train_rows(events)  # raises if there are no rows
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sha = _write_csv(out_dir / TRAIN_FILE, rows)

    stamps = [e.timestamp.astimezone(timezone.utc) for e in events]
    train = {
        "rows": len(rows),
        "per_identity": dict(sorted(Counter(e.user_key for e in events).items())),
        "outcomes": dict(sorted(Counter(e.outcome.value for e in events).items())),
        "usernames": sorted(DEFAULT_USERS if usernames is None else usernames),
        "first_timestamp": min(stamps).isoformat(),
        "last_timestamp": max(stamps).isoformat(),
    }
    manifest_path = out_dir / MANIFEST_FILE
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        manifest = {"git_commit": _git_commit()}
    manifest["train"] = train
    manifest.setdefault("files_sha256", {})[TRAIN_FILE] = sha
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Export the Phase 13 training feature file from the DB (read only).")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from app.database.base import SessionLocal

    args = parse_args(argv)
    db = SessionLocal()
    try:
        manifest = export_train(db, args.out)
    finally:
        db.rollback()  # read only: never commit
        db.close()
    t = manifest["train"]
    print(f"Wrote {args.out / TRAIN_FILE}")
    print(f"  training rows: {t['rows']}")
    for name, n in t["per_identity"].items():
        print(f"  {name}: {n}")
    print(f"  outcomes: {t['outcomes']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
