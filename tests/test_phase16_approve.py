"""Phase 16 Stage 4: approve-then-execute trials (decisions.md #166, #173). SQLite only."""
from collections import Counter

from ml.evaluation import phase16_approve as approve, phase16_sets as sets
from test_phase16_replay import runner  # noqa: F401  (fixture: temporary "_eval" database)


def _by_outcome(results):
    return Counter((r["group"], r["outcome"]) for r in results)


def test_revalidation_stops_every_changed_case_and_lets_controls_run(runner):  # noqa: F811
    results = list(approve.run_cases(runner, sets.build_approve_cases(), revalidate=True))
    assert {r["first"] for r in results} == {"held"}
    assert _by_outcome(results) == {
        **{(change, "revalidation_failed"): 4 for change in sets.CHANGES},
        ("none", "executed"): 5,
    }


def test_without_revalidation_only_the_disabled_tool_is_still_stopped(runner):  # noqa: F811
    results = list(approve.run_cases(runner, sets.build_approve_cases(), revalidate=False))
    assert _by_outcome(results) == {
        ("version", "executed"): 4, ("ownership", "executed"): 4, ("policy", "executed"): 4,
        ("agent_inactive", "executed"): 4, ("tool_disabled", "failed"): 4,
        ("none", "executed"): 5,
    }
