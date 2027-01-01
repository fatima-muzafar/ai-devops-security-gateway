"""
Phase 16 freeze list (decisions.md #161, #173). Run from backend/:

    python -m ml.evaluation.phase16_freeze write    (once, then commit freeze.json)
    python -m ml.evaluation.phase16_freeze check

Reads files only. No database, no `app` import.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
FREEZE_FILE = Path(__file__).resolve().parent / "freeze.json"

SOURCES = (
    "app/gateway/risk_constants.py",
    "app/gateway/risk.py",
    "app/gateway/decision.py",
    "app/gateway/ml_scoring.py",  # 24 h window and 60 s retry
    "app/database/behavior.py",  # working hours
    "app/database/seed.py",  # ownership and policy
    "ml/data/scenario_constants.py",
)
MODEL = ("ml/models/isolation_forest.joblib", "ml/models/model_meta.json")  # meta: thresholds
SETS = tuple(
    f"ml/data/generated/phase16/{name}.jsonl"
    for name in ("unauthorized", "normal", "sequences", "approve_cases")
)
GROUPS = {"sources": SOURCES, "model": MODEL, "sets": SETS}


def file_hash(path: Path, *, text: bool) -> str:
    data = Path(path).read_bytes()
    if text:  # Git on Windows may check sources out with CRLF
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def compute(root: Path = BACKEND_DIR) -> dict[str, dict[str, str]]:
    return {
        group: {name: file_hash(Path(root) / name, text=group == "sources") for name in names}
        for group, names in GROUPS.items()
    }


def differences(frozen: dict, current: dict) -> list[str]:
    return [
        name
        for group in current
        for name, digest in current[group].items()
        if frozen.get(group, {}).get(name) != digest
    ]


def write(root: Path = BACKEND_DIR, out: Path = FREEZE_FILE, *, force: bool = False) -> dict:
    if Path(out).exists() and not force:
        raise FileExistsError(f"{out} exists. A new freeze means a full rerun (--force).")
    frozen = compute(root)
    Path(out).write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    return frozen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 16 freeze list")
    parser.add_argument("command", choices=("write", "check"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "write":
        frozen = write(force=args.force)
        print(f"Wrote {FREEZE_FILE}: {sum(len(v) for v in frozen.values())} files")
        print(f"  model sha256: {frozen['model'][MODEL[0]]}")
        return 0
    changed = differences(json.loads(FREEZE_FILE.read_text(encoding="utf-8")), compute())
    print("Freeze OK" if not changed else "CHANGED since freeze: " + ", ".join(changed))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
