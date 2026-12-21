"""Self-consistency voting and the verifier (critic) agent, with a fake LLM."""

import itertools
import json
import re

from conftest import PRD, SAMPLE, answer, compliance_answer, shown_line

from spec2code import agents, pipeline
from spec2code.assess import assess
from spec2code.llm import FakeLLM
from spec2code.prd import load_prd
from spec2code.repo import CodeIndex

REQS = {r.id: r for r in load_prd(PRD)}
INDEX = CodeIndex(SAMPLE)


def chunks(rid):
    return INDEX.evidence_for(REQS[rid])


def judge_votes(statuses, verifier=None):
    """Judge answers cycle through `statuses` (None = an invalid answer); the verifier uses `verifier` or holds."""
    it = itertools.cycle(statuses)

    def respond(system, user):
        if system == agents.VERIFIER_SYSTEM:
            return verifier(user) if verifier else answer(system, user)
        if system == agents.COMPLIANCE_SYSTEM:
            status = next(it)
            return "not json" if status is None else compliance_answer(user, status)
        return answer(system, user)
    return FakeLLM(respond)


def test_two_of_three_agree_gives_confidence_067_and_keeps_the_verdict():
    llm = judge_votes(["partial", "partial", "missing"])
    a = assess(llm, REQS["R5"], chunks("R5"))
    assert (a.status, a.confidence, a.votes) == ("partial", 0.67, {"partial": 2, "missing": 1})
    assert a.verifier and a.verifier.verdict_holds
    assert llm.temperatures[:3] == [0.7, 0.7, 0.7]  # judge runs are sampled
    assert llm.temperatures[3] is None  # verifier uses the client's low default temperature
    assert llm.usage.by_agent["judge"]["calls"] == 3 and llm.usage.by_agent["verifier"]["calls"] == 1


def test_low_confidence_abstains_and_skips_the_verifier():
    llm = judge_votes(["done", "partial", "missing"])
    a = assess(llm, REQS["R5"], chunks("R5"))
    assert a.status == "needs_review" and a.judged_status is None and a.confidence == 0.33
    assert "No majority" in a.review_reasons[0] and a.verifier is None
    assert agents.VERIFIER_SYSTEM not in llm.systems


def test_invalid_runs_count_against_confidence():
    # each invalid run is retried twice inside the client, then counts as a disagreeing vote
    llm = judge_votes(["partial", None, None, None, "partial", "missing"])
    a = assess(llm, REQS["R5"], chunks("R5"), samples=4)
    assert a.votes == {"partial": 2, "invalid": 1, "missing": 1}
    assert a.status == "needs_review" and a.confidence == 0.5 and "Low confidence" in a.review_reasons[0]
    assert a.judged_status == "partial"  # kept so eval can tell whether abstaining avoided a wrong verdict


def test_single_sample_uses_default_temperature():
    llm = judge_votes(["done"])
    a = assess(llm, REQS["R4"], chunks("R4"), samples=1)
    assert (a.status, a.confidence, llm.temperatures[0]) == ("done", 1.0, None)


def challenge(prompt):
    """A verifier that disagrees with a 'done' verdict and backs it with a real line."""
    rid = re.search(r"Requirement (R\d+)", prompt).group(1)
    criterion = re.search(r"\[MET\] (.+)", prompt).group(1)
    path, line = shown_line(prompt, "notifyLearner(")
    return json.dumps({"requirement_id": rid, "verdict_holds": False, "summary": "The notification is not a confirmation.",
                       "counter_arguments": [{"criterion": criterion, "judged_met": True,
                                              "argument": "Only an in-memory push; nothing reaches the learner.",
                                              "evidence": [{"path": path, "line": line, "note": "no delivery"}]}]})


def test_verifier_with_evidence_downgrades_to_human_review_and_report_shows_both(repo, tmp_path):
    def respond(system, user):
        if system == agents.VERIFIER_SYSTEM and "Requirement R4" in user:
            return challenge(user)
        return answer(system, user)  # judges answer like a careful reviewer: R4 is done, 3 of 3

    state = pipeline.analyze(repo, PRD, tmp_path / "run", FakeLLM(respond), pipeline.Settings(lint=False, trace=False))
    r4 = state["results"]["R4"]
    assert r4["status"] == "needs_review" and r4["judged_status"] == "done" and not r4["verifier"]["verdict_holds"]
    report = (tmp_path / "run" / "REPORT.md").read_text()
    assert "⚠️ challenged" in report and "**Judge:**" in report and "**Verifier (challenge):**" in report
    assert "Only an in-memory push" in report and "majority verdict was **✅ Done**" in report


def test_verifier_counter_argument_without_evidence_is_rejected_and_verdict_is_marked_unverified():
    bare = json.dumps({"requirement_id": "R4", "verdict_holds": False, "summary": "I just doubt it.",
                       "counter_arguments": [{"criterion": REQS["R4"].criteria[0], "judged_met": True,
                                              "argument": "Feels wrong.", "evidence": []}]})
    llm = judge_votes(["done"], verifier=lambda user: bare)
    a = assess(llm, REQS["R4"], chunks("R4"))
    assert a.status == "done" and a.verifier is None and "needs evidence lines" in a.verifier_error
    assert llm.usage.by_agent["verifier"]["calls"] == 3  # first answer + 2 retries


def test_verifier_must_argue_against_what_the_judge_actually_said():
    wrong_side = json.dumps({"requirement_id": "R4", "verdict_holds": False, "summary": "s",
                             "counter_arguments": [{"criterion": REQS["R4"].criteria[0], "judged_met": False,
                                                    "argument": "x", "evidence": []}]})
    llm = judge_votes(["done"], verifier=lambda user: wrong_side)
    assess(llm, REQS["R4"], chunks("R4"))
    assert "judged_met for" in llm.prompts[-1] and "must be True" in llm.prompts[-1]


def test_full_analyze_reports_confidence_verifier_and_usage_per_agent(repo, tmp_path):
    state = pipeline.analyze(repo, PRD, tmp_path / "run", FakeLLM(answer))
    by_agent = state["usage"]["by_agent"]
    assert {a: by_agent[a]["calls"] for a in by_agent} == {"prd_lint": 6, "judge": 18, "verifier": 6, "trace": 6}
    report = (tmp_path / "run" / "REPORT.md").read_text()
    assert "| ID | Requirement | Status | Confidence | Verifier | Summary |" in report
    assert "1.00 (3/3)" in report and "✅ holds" in report and "| judge | 18 |" in report
    assert "## PRD quality" in report and (tmp_path / "run" / "PRD_REVIEW.md").exists()
    assert pipeline.evaluate(tmp_path / "run", PRD.parent.parent / "expected_statuses.json")["accuracy"] == 1.0
