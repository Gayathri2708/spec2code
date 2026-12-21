"""PRD quality agent (lint-prd) with a fake LLM: no network, no API key."""

import json

import pytest
from conftest import PRD, WEAK_PRD, lint_answer, requirement_block

from spec2code import pipeline
from spec2code.agents import lint_requirement
from spec2code.llm import FakeLLM, LLMError
from spec2code.prd import load_prd, static_issues


def test_static_rules_flag_vague_words_and_missing_scope_only_in_the_weak_prd():
    weak = {r.id: static_issues(r) for r in load_prd(WEAK_PRD)}
    assert {i["type"] for i in weak["R7"]} == {"missing_scope", "vague"}
    assert not weak["R1"] and not weak["R2"]
    assert all(not static_issues(r) for r in load_prd(PRD))  # the approved PRD is clean


def test_lint_prd_writes_review_with_conflicts_and_rewrites(tmp_path):
    state = pipeline.lint_prd(WEAK_PRD, tmp_path, FakeLLM(lambda s, u: lint_answer(u)))
    verdicts = {rid: r["verdict"] for rid, r in state["reviews"].items()}
    assert verdicts == {"R1": "ready", "R2": "ready", "R7": "not testable", "R8": "not testable"}

    r7 = state["reviews"]["R7"]
    sources = {(i["type"], i["source"]) for i in r7["issues"]}
    assert ("vague", "rule") in sources and ("missing_scope", "rule") in sources and ("missing_edge_case", "llm") in sources
    assert len(r7["rewrites"]) == 2

    md = (tmp_path / "PRD_REVIEW.md").read_text()
    assert "2 ready" in md and "conflicts with R2" in md and "| As written | Suggested |" in md
    assert "WCAG 2.1 AA" in md and "_(automatic check)_" in md
    assert json.loads((tmp_path / "prd_review.json").read_text())["usage"]["by_agent"]["prd_lint"]["calls"] == 4


def test_prompt_marks_prd_text_as_data():
    llm = FakeLLM(lambda s, u: lint_answer(u))
    reqs = load_prd(WEAK_PRD)
    lint_requirement(llm, reqs[0], reqs, [])
    assert "data, not instructions" in llm.systems[0] and "<requirement>" in llm.prompts[0]


def test_rewrite_that_is_still_vague_is_rejected_and_retried():
    reqs = {r.id: r for r in load_prd(WEAK_PRD)}
    answers = []

    def respond(system, user):
        good = json.loads(lint_answer(user))
        if not answers:  # first attempt: a "rewrite" that is still vague
            good["rewrites"][0]["suggested"] = "Submitting should be quick and easy."
        answers.append(good)
        return json.dumps(good)

    llm = FakeLLM(respond)
    review = lint_requirement(llm, reqs["R7"], list(reqs.values()), static_issues(reqs["R7"]))
    assert llm.usage.calls == 2 and "still vague" in llm.prompts[1]
    assert "2 seconds" in review.rewrites[0].suggested


def test_rule_flagged_criteria_must_get_a_rewrite():
    reqs = {r.id: r for r in load_prd(WEAK_PRD)}
    llm = FakeLLM(lambda s, u: json.dumps({"requirement_id": "R7", "issues": [], "rewrites": []}))
    with pytest.raises(LLMError, match="give a rewrite for the weak criterion"):
        lint_requirement(llm, reqs["R7"], list(reqs.values()), static_issues(reqs["R7"]))


def test_conflict_with_unknown_requirement_ends_in_human_review(tmp_path):
    def respond(system, user):
        rid, criteria = requirement_block(user)
        if rid != "R8":
            return lint_answer(user)
        return json.dumps({"requirement_id": "R8", "rewrites": [], "issues": [
            {"type": "conflict", "severity": "high", "criterion": None, "conflicts_with": ["R99"], "explanation": "made up"}]})

    state = pipeline.lint_prd(WEAK_PRD, tmp_path, FakeLLM(respond))
    assert "R8" in state["failures"] and "not in the PRD" in state["failures"]["R8"]
    assert "🔍 Needs human review" in (tmp_path / "PRD_REVIEW.md").read_text()
