"""Traceability matrix: criterion -> code evidence -> tests, with Given/When/Then suggestions (fake LLM)."""

import json

import pytest
from conftest import PRD, ROOT, SAMPLE, answer, trace_answer

from spec2code import pipeline
from spec2code.agents import trace_tests
from spec2code.evaluation import load_trace_key, score_trace
from spec2code.llm import FakeLLM, LLMError
from spec2code.models import CodeChunk, Requirement
from spec2code.prd import load_prd
from spec2code.repo import CodeIndex, is_assertion, is_test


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
    assert "## Traceability" in report and "1 tested, 9 untested" in report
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


# ---------- assertion rule: a test counts only if it asserts the criterion's expected outcome ----------

@pytest.mark.parametrize("line", [
    "  assert.ok(sent.some((n) => n.learnerId === 'learner-1'));",
    "  assert.equal(res.status, 415);",
    "  expect(res.status).toBe(413);",
    "  res.body.should.have.property('total');",
    "  t.is(res.status, 409);",
    "    assert response.status_code == 409",
    "    self.assertEqual(page.total, 25)",
    "    with pytest.raises(ValueError):",
])
def test_assertion_lines_are_recognised(line):
    assert is_assertion(line)


@pytest.mark.parametrize("line", [
    "    file: { fileName: 'essay.pdf', mimeType: 'application/pdf', sizeBytes: 1000, contentBase64: 'AA==' },",
    "  const submission = await submissionService.submit({",
    "  for (let i = 0; i < 25; i++) Submission.create({ assignmentId: 'p1' });",
    "  // assert that other types are rejected (TODO)",
    "  # assert later",
    "",
])
def test_setup_calls_and_comments_are_not_assertions(line):
    assert not is_assertion(line)


SUBMIT_TEST = CodeChunk(path="test/submission.test.js", start_line=7, end_line=16, name="a submission is stored",
                        text=(SAMPLE / "test" / "submission.test.js").read_text().split("\n", 6)[6].rstrip("\n"))
R1 = Requirement(id="R1", title="File type and size limits",
                 criteria=["Only PDF and DOCX files are accepted; any other type is rejected with HTTP 415 and a clear message."])


def test_exercising_the_code_path_without_asserting_the_outcome_is_rejected():
    """The mistake from the first real run: R1 marked tested because the test submits a PDF (line 11)."""
    bad = json.dumps({"requirement_id": "R1", "criteria": [{"criterion": R1.criteria[0], "suggested_tests": [],
                      "tests": [{"path": "test/submission.test.js", "line": 11, "reason": "submits a PDF"}]}]})
    good = json.dumps({"requirement_id": "R1", "criteria": [{"criterion": R1.criteria[0], "tests": [], "suggested_tests": [
        {"title": "Reject a PNG", "given": "a learner", "when": "they submit image.png", "then": "HTTP 415 with a message"}]}]})
    answers = iter([bad, good])
    llm = FakeLLM(lambda s, u: next(answers))
    result = trace_tests(llm, R1, [SUBMIT_TEST], [["src/services/storage.js:4"]])
    assert "test/submission.test.js:11 is not an assertion" in llm.prompts[1]
    assert result.criteria[0].tests == [] and result.criteria[0].suggested_tests[0].title == "Reject a PNG"
    assert "asserts the criterion's expected outcome" in llm.systems[0]


def test_citing_the_assertion_line_is_accepted():
    req = Requirement(id="R4", title="Confirmation", criteria=["The learner receives a notification confirming the submission."])
    ok = json.dumps({"requirement_id": "R4", "criteria": [{"criterion": req.criteria[0], "suggested_tests": [],
                     "tests": [{"path": "test/submission.test.js", "line": 15, "reason": "asserts a notification to the learner"}]}]})
    llm = FakeLLM(lambda s, u: ok)
    assert trace_tests(llm, req, [SUBMIT_TEST], [[]]).criteria[0].tests[0].line == 15 and llm.usage.calls == 1


# ---------- traceability answer key and scoring ----------

TRACE_KEY = ROOT / "examples" / "expected_traceability.json"


def test_traceability_key_matches_the_prd_and_labels_all_ten_criteria():
    key = load_trace_key(TRACE_KEY)
    reqs = load_prd(PRD)
    assert [c["criterion"] for r in reqs for c in key[r.id]] == [c for r in reqs for c in r.criteria]
    labels = {(rid, i): c["expected"] for rid, cs in key.items() for i, c in enumerate(cs)}
    assert len(labels) == 10 and labels[("R1", 0)] == "untested" and all(c.get("why") for cs in key.values() for c in cs)


def test_eval_scores_tested_untested_and_names_false_tested(repo, tmp_path):
    run = tmp_path / "run"
    pipeline.analyze(repo, PRD, run, FakeLLM(answer), pipeline.Settings(lint=False))
    result = pipeline.evaluate(run, ROOT / "examples" / "expected_statuses.json", TRACE_KEY)
    t = result["traceability"]
    assert (t["accuracy"], t["cases"], t["false_tested"], t["missed_tests"]) == (1.0, 10, [], [])
    assert "## Traceability (tested / untested)" in (run / "EVAL.md").read_text()

    state = pipeline.load_state(run)  # the first real run's mistake, replayed: R1 criterion 1 marked tested
    state["traceability"][0]["status"] = "tested"
    t = score_trace(state["traceability"], load_trace_key(TRACE_KEY))
    assert t["accuracy"] == 0.9 and t["false_tested"] == [f"R1: {state['traceability'][0]['criterion']}"]


def test_out_of_date_traceability_key_is_an_error():
    rows = [{"requirement_id": "R1", "criterion": "Something else entirely.", "status": "untested"}]
    with pytest.raises(ValueError, match="out of date for R1 criterion 1"):
        score_trace(rows, load_trace_key(TRACE_KEY))


def test_runs_without_traceability_are_scored_on_status_only(repo, tmp_path):
    pipeline.analyze(repo, PRD, tmp_path / "run", FakeLLM(answer), pipeline.Settings(lint=False, trace=False))
    assert "traceability" not in pipeline.evaluate(tmp_path / "run", ROOT / "examples" / "expected_statuses.json", TRACE_KEY)
