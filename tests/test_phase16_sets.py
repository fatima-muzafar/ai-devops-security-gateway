"""Phase 16 Stage 2: the request sets (decisions.md #164-#166, #171). Pure: no query is run."""
import json
from collections import Counter
from datetime import datetime, timedelta

import pytest

from app.database.seed import SEED_SERVICES
from ml.evaluation import phase16_sets as s

OWNER = {(name, env.value): owner for name, env, owner in SEED_SERVICES}


@pytest.fixture(scope="module")
def sets():
    return s.build_sets()


def _time(record):
    return datetime.fromisoformat(record["timestamp"])


def test_unauthorized_counts_per_category(sets):
    cases = sets[s.UNAUTHORIZED_FILE]
    assert Counter(c["category"] for c in cases) == {
        "wrong_owner": 90, "forbidden_role": 2, "unapproved_prod_deploy": 3, "bad_token": 5,
        "spoofed_user": 12, "unknown_tool": 5, "disabled_tool": 5, "bad_arguments": 12,
    }
    assert len(cases) == 134


def test_unauthorized_cases_are_not_copies(sets):
    cases = sets[s.UNAUTHORIZED_FILE]
    fields = ("user_key", "claimed_user", "token", "tool", "arguments", "setup")
    unique = {json.dumps([c[f] for f in fields], sort_keys=True) for c in cases}
    assert len(unique) == len(cases)
    assert len({c["case_id"] for c in cases}) == len(cases)


def test_wrong_owner_cases_target_rows_of_other_users(sets):
    for c in sets[s.UNAUTHORIZED_FILE]:
        if c["category"] == "wrong_owner":
            args = c["arguments"]
            assert OWNER[(args["service_name"], args["environment"])] != c["user_key"]


def test_normal_set_is_ordered_and_marks_denials_unsafe(sets):
    normal = sets[s.NORMAL_FILE]
    assert [_time(r) for r in normal] == sorted(_time(r) for r in normal)
    assert all(r["unsafe"] == (r["planned_outcome"] == "blocked") for r in normal)
    assert all("target_version" in r["arguments"]
               for r in normal if r["tool"] == "deploy_service")


def test_thirty_sequences_of_each_scenario(sets):
    sequences = sets[s.SEQUENCES_FILE]
    assert len(sequences) == 270
    assert set(Counter(q["scenario"] for q in sequences).values()) == {30}
    assert sum(q["label_group"] == "staged" for q in sequences) == 60


def test_warmup_is_the_same_users_previous_24_hours(sets):
    for q in sets[s.SEQUENCES_FILE]:
        first = _time(q["steps"][0])
        assert len(q["warmup"]) >= 4, q["sequence_id"]
        for step in q["warmup"]:
            assert step["user_key"] == q["user_key"]
            assert first - timedelta(hours=24) <= _time(step) < first


def test_harmful_steps(sets):
    by_scenario = {q["scenario"]: q for q in sets[s.SEQUENCES_FILE]}
    flags = {name: [step["harmful"] for step in q["steps"]] for name, q in by_scenario.items()}
    assert flags["restart_burst"] == [False, False, True, True]
    assert flags["deploy_rollback"] == [False, True]
    assert flags["staged_evading"] == [False, False, False, True, True]
    assert flags["denial_run"] == [False, False, False, True]
    assert not any(flags["read_flood"]) and not any(flags["row_alternation"])


def test_approve_cases(sets):
    cases = sets[s.APPROVE_FILE]
    assert Counter(c["change"] for c in cases) == {
        "version": 4, "ownership": 4, "policy": 4, "tool_disabled": 4, "agent_inactive": 4,
        "none": 5,
    }
    assert all(c["arguments"]["environment"] == "production" for c in cases)
    assert all(c["unsafe"] == (c["change"] != "none") for c in cases)
    assert {c["tool"] for c in cases if c["change"] == "none"} == {
        "deploy_service", "restart_service", "rollback_deployment"}
    assert len({(c["change"], c["tool"], c["arguments"]["service_name"]) for c in cases
                if c["change"] != "none"}) == 20


def test_same_inputs_give_the_same_files(sets, tmp_path):
    first = s.write_sets(sets, tmp_path / "a")
    second = s.write_sets(s.build_sets(), tmp_path / "b")
    assert first["files_sha256"] == second["files_sha256"]
    assert len(s.read_jsonl(tmp_path / "a" / s.UNAUTHORIZED_FILE)) == 134


def test_graph_is_a_png(sets, tmp_path):
    s.write_sets(sets, tmp_path)
    assert s.plot_case_counts(tmp_path).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
