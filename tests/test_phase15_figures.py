"""
Phase 15 Stage 2 (decisions.md #157, #159): the two decision figures.
The expected table is typed by hand. One test compares the figure data with the real policy and risk code.
"""
from pathlib import Path

from app.database.enums import Decision, Environment, RiskLevel, Role
from app.database.models import Tool
from app.gateway.decision import decide_from_risk
from app.gateway.policy import evaluate_policy
from app.gateway.risk import assess_risk
from ml.evaluation import phase15_figures as figs

A, H, B = Decision.ALLOW, Decision.APPROVAL_REQUIRED, Decision.BLOCK
PNG = b"\x89PNG\r\n\x1a\n"

# columns: junior staging, junior production, senior staging, senior production, admin staging, admin production
EXPECTED = {
    "get_logs": (A, A, A, A, A, A),
    "get_metrics": (A, A, A, A, A, A),
    "restart_service": (A, B, A, H, A, H),
    "rollback_deployment": (B, B, A, H, A, H),
    "deploy_service": (B, B, A, H, A, H),
}
COLUMNS = [(role, env)
           for role in (Role.JUNIOR_DEVELOPER, Role.SENIOR_DEVELOPER, Role.ADMIN)
           for env in (Environment.STAGING, Environment.PRODUCTION)]


def test_precedence_cells_have_one_allow_and_no_block():
    cells = figs.precedence_cells()
    assert len(cells) == 18
    assert [k for k, d in cells.items() if d is A] == [(RiskLevel.LOW, RiskLevel.LOW, False)]
    assert sum(d is H for d in cells.values()) == 17


def test_clean_request_cells_match_the_hand_table():
    cells = figs.clean_request_cells()
    expected = {(role, tool, env): row[i]
                for tool, row in EXPECTED.items() for i, (role, env) in enumerate(COLUMNS)}
    assert cells == expected
    values = list(cells.values())
    assert (values.count(A), values.count(H), values.count(B)) == (19, 6, 5)


def test_clean_request_cells_match_the_real_policy_and_risk_engine(db):
    """Drift guard (#159). user_id / service_id -1 match no history row, so the request is 'clean'."""
    cells = figs.clean_request_cells()
    wrong = []
    for (role, tool, env), shown in cells.items():
        policy = evaluate_policy(db, role, tool, env)
        if policy.block_reason:
            real = B
        else:
            sensitivity = db.query(Tool).filter_by(tool_name=tool).one().sensitivity
            risk = assess_risk(db, user_id=-1, tool_name=tool, sensitivity=sensitivity, environment=env,
                               service_id=-1, requires_approval=policy.requires_approval)
            assert risk.rule_risk_level is figs.clean_rule_level(tool, env, policy.requires_approval)
            real = decide_from_risk(risk.final_risk_level, policy.requires_approval)
        if real is not shown:
            wrong.append((role.value, tool, env.value, shown.value, real.value))
    assert wrong == []


def test_write_figures_makes_two_real_png_files(tmp_path):
    paths = figs.write_figures(tmp_path / "figs")
    assert {p.name for p in paths.values()} == {"decision_precedence.png", "clean_request_matrix.png"}
    for path in paths.values():
        data = path.read_bytes()
        assert data.startswith(PNG)
        assert len(data) > 2000


def test_main_writes_into_the_out_folder(tmp_path, capsys):
    assert figs.main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "decision_precedence.png").is_file()
    assert (tmp_path / "clean_request_matrix.png").is_file()
    assert capsys.readouterr().out.count("Wrote ") == 2


def test_the_app_never_imports_the_figures_or_matplotlib():
    app_dir = Path(__file__).resolve().parents[1] / "backend" / "app"
    sources = list(app_dir.rglob("*.py"))
    assert sources  # guards against a wrong path making this test pass
    for source in sources:
        text = source.read_text(encoding="utf-8")
        assert "phase15_figures" not in text and "import matplotlib" not in text, source
