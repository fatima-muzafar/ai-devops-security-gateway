"""
Phase 15 Stage 2 (decisions.md #157, #159): two thesis figures about DESIGN behaviour (not detection quality).

Run from backend/:  python -m ml.evaluation.phase15_figures [--out DIR]

No DB query. The Gateway never imports this module.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402

from app.database.enums import Decision, Environment, RiskLevel, Role  # noqa: E402
from app.database.seed import SEED_POLICIES  # noqa: E402
from app.gateway.decision import decide_from_risk  # noqa: E402
from app.gateway.risk import _PRODUCTION_LEVEL, STATE_CHANGING_TOOLS, max_level  # noqa: E402
from app.mcp.registry import TOOL_REGISTRY  # noqa: E402
from ml.data.dataset_builder import DEFAULT_OUT  # noqa: E402

DPI = 200
LEVELS = (RiskLevel.LOW, RiskLevel.MEDIUM, RiskLevel.HIGH)
ROLES = (Role.JUNIOR_DEVELOPER, Role.SENIOR_DEVELOPER, Role.ADMIN)
ENVIRONMENTS = (Environment.STAGING, Environment.PRODUCTION)
TOOLS = ("get_logs", "get_metrics", "restart_service", "rollback_deployment", "deploy_service")
FILES = {"precedence": "decision_precedence.png", "clean_request": "clean_request_matrix.png"}

_STYLE = {  # decision -> (colour index, cell text, colour); the text is always shown
    Decision.ALLOW: (0, "ALLOW", "#a6dba0"),
    Decision.APPROVAL_REQUIRED: (1, "APPROVAL", "#fdd36a"),
    Decision.BLOCK: (2, "BLOCK", "#f4a09a"),
}


def precedence_cells() -> dict[tuple[RiskLevel, RiskLevel, bool], Decision]:
    """(rule level, ML level, approval flag) -> decision, for a request that passed every hard check."""
    return {
        (rule, ml, flag): decide_from_risk(max_level(rule, ml), flag)
        for flag in (False, True)
        for rule in LEVELS
        for ml in LEVELS
    }


def clean_rule_level(tool: str, environment: Environment, requires_approval: bool) -> RiskLevel:
    """assess_risk() for a request with NO history (#159); the test compares it with the real engine."""
    if tool not in STATE_CHANGING_TOOLS:
        return RiskLevel.LOW
    levels = [RiskLevel.LOW]
    if environment is Environment.PRODUCTION:
        levels.append(_PRODUCTION_LEVEL[TOOL_REGISTRY[tool]["sensitivity"]][0])
    if requires_approval:
        levels.append(RiskLevel.HIGH)
    return max_level(*levels)


def clean_request_cells() -> dict[tuple[Role, str, Environment], Decision]:
    """(role, tool, environment) -> decision for an owned row, no history, ML LOW."""
    cells = {}
    for role in ROLES:
        for tool in TOOLS:
            for env in ENVIRONMENTS:
                key = (role, tool, env)
                if key not in SEED_POLICIES:  # default-deny: a Step 1 hard check
                    cells[key] = Decision.BLOCK
                    continue
                flag = SEED_POLICIES[key]
                final = max_level(clean_rule_level(tool, env, flag), RiskLevel.LOW)
                cells[key] = decide_from_risk(final, flag)
    return cells


def _grid(ax, rows: list[list[Decision]], x_labels, y_labels) -> None:
    cmap = ListedColormap([style[2] for style in _STYLE.values()])
    ax.imshow([[_STYLE[d][0] for d in row] for row in rows], cmap=cmap, vmin=0, vmax=2, aspect="auto")
    for i, row in enumerate(rows):
        for j, decision in enumerate(row):
            ax.text(j, i, _STYLE[decision][1], ha="center", va="center", fontsize=9)
    ax.set_xticks(range(len(x_labels)))
    ax.set_xticklabels(x_labels, fontsize=8)
    ax.set_yticks(range(len(y_labels)))
    ax.set_yticklabels(y_labels, fontsize=8)


def _save(fig, note: str, path: Path) -> None:
    fig.text(0.5, 0.01, note, ha="center", fontsize=7)
    fig.tight_layout(rect=(0, 0.05, 1, 0.95))
    fig.savefig(path, dpi=DPI)
    plt.close(fig)


def plot_precedence(path: Path) -> None:
    cells = precedence_cells()
    names = [level.value for level in LEVELS]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2))
    for ax, flag in zip(axes, (False, True)):
        _grid(ax, [[cells[(rule, ml, flag)] for ml in LEVELS] for rule in LEVELS], names, names)
        ax.set_xlabel("ML risk level")
        ax.set_ylabel("Rule risk level")
        ax.set_title(f"Policy approval flag: {'on' if flag else 'off'}", fontsize=10)
    fig.suptitle("Decision after all hard checks passed (hard check failure = BLOCK)", fontsize=11)
    _save(fig, "Design behaviour, not measured results. APPROVAL = APPROVAL_REQUIRED.", path)


def plot_clean_request(path: Path) -> None:
    cells = clean_request_cells()
    columns = [(role, env) for role in ROLES for env in ENVIRONMENTS]
    rows = [[cells[(role, tool, env)] for role, env in columns] for tool in TOOLS]
    labels = [f"{role.value.split('_')[0]}\n{env.value}" for role, env in columns]
    fig, ax = plt.subplots(figsize=(10, 4.8))
    _grid(ax, rows, labels, TOOLS)
    fig.suptitle("Decision for a clean request (no history, ML LOW)", fontsize=11)
    _save(fig, "Assumes the user owns the service. Design behaviour, not measured results. "
               "APPROVAL = APPROVAL_REQUIRED.", path)


def write_figures(out_dir: Path) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {key: out_dir / name for key, name in FILES.items()}
    plot_precedence(paths["precedence"])
    plot_clean_request(paths["clean_request"])
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 15 decision figures.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT / "phase15")
    args = parser.parse_args(argv)
    for path in write_figures(args.out).values():
        print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
