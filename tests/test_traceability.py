"""Traceability matrix: criterion -> code evidence -> tests, with Given/When/Then suggestions (fake LLM)."""

import json

import pytest
from conftest import PRD, SAMPLE, answer, trace_answer

from spec2code import pipeline
from spec2code.agents import trace_tests
from spec2code.llm import FakeLLM, LLMError
from spec2code.models import CodeChunk, Requirement
from spec2code.repo import CodeIndex, is_test


def test_tests_and_product_code_are_indexed_separately():
    assert is_test("test/submission.test.js") and is_test("pkg/tests/test_api.py") and is_test("lib/a_test.dart")
    assert not is_test("src/services/submissionService.js")
    tests = CodeIndex(SAMPLE, tests=True)
    assert [c.name for c in tests.chunks] == ["a submission is stored, audited and the learner is notified"]
    assert all(not is_test(c.path) for c in CodeIndex(SAMPLE).chunks)


def test_analyze_writes_traceability_and_marks_untested(repo, tmp_path):
    run = tmp_path / "run"
    state = pipeline.analyze(repo, PRD, run, FakeLLM(answer))
    assert len(state["traceability"]) == 10  # every acceptance criterion in the PRD
    r4 = next(r for r in state["traceability"] if r["requirement_id"] == "R4")
    assert r4["status"] == "tested" and r4["tests"][0].startswith("test/submission.test.js:")
    assert r4["code_evidence"] and not r4["suggested_tests"]
    r1 = [r for r in state["traceability"] if r["requirement_id"] == "R1"]
    assert all(r["status"] == "untested" and r["suggested_tests"] for r in r1)

    matrix = (run / "TRACEABILITY.md").read_text()
    assert "| Req | Criterion | Met | Code evidence | Tests | Status |" in matrix
    assert "⚠️ untested" in matrix and "🧪 tested" in matrix and "- Given a learner" in matrix
    report = (run / "REPORT.md").read_text()
    assert "## Traceability" in report and "2 tested, 8 untested" in report
    assert not list(repo.rglob("*.generated*")) and json.loads((run / "results.json").read_text())["trace_failures"] == {}


def test_test_link_outside_the_excerpts_is_rejected_then_recovers():
    req = Requirement(id="R4", title="Confirmation", criteria=["The learner receives a notification"])
    chunk = CodeChunk(path="test/a.test.js", start_line=5, end_line=7, name="notifies", text="x\nassert.ok(sent.some(n))\ny")
    answers = iter([
        json.dumps({"requirement_id": "R4", "criteria": [{"criterion": req.criteria[0],
                    "tests": [{"path": "test/a.test.js", "line": 40, "reason": "made up"}]}]}),
        trace_answer("Requirement R4\n- The learner receives a notification\nTEST EXCERPTS\n--- test/a.test.js (lines 5-7, n) ---\n"
                     "   6 | assert.ok(sent.some(n))"),
    ])
    llm = FakeLLM(lambda s, u: next(answers))
    result = trace_tests(llm, req, [chunk], [["src/notify.js:6"]])
    assert result.criteria[0].tests[0].line == 6
    assert "not inside the test excerpts" in llm.prompts[1] and "src/notify.js:6" in llm.prompts[0]


def test_untested_criterion_must_get_given_when_then_suggestions():
    req = Requirement(id="R1", title="Limits", criteria=["Files over 20 MB are rejected with HTTP 413"])
    bare = json.dumps({"requirement_id": "R1", "criteria": [{"criterion": req.criteria[0], "tests": [], "suggested_tests": []}]})
    llm = FakeLLM(lambda s, u: bare)
    with pytest.raises(LLMError, match="suggest 1 to 3 Given/When/Then"):
        trace_tests(llm, req, [], [[]])
    assert "(no test files matched this requirement)" in llm.prompts[0]
