"""End-to-end pipeline tests with a fake LLM (no network, no API key)."""

import json
import subprocess

import pytest
from conftest import PRD, answer

from spec2code import pipeline
from spec2code.agents import check_compliance
from spec2code.llm import FakeLLM, LLMError
from spec2code.models import Requirement


def fake():
    return FakeLLM(answer)


def test_compliance_rejects_evidence_the_model_was_not_shown_then_recovers():
    req = Requirement(id="R4", title="Confirmation", criteria=["Learner is notified"])
    from spec2code.models import CodeChunk

    chunk = CodeChunk(path="src/a.js", start_line=10, end_line=12, name="f", text="a\nnotifyLearner(x)\nc")
    answers = iter([
        json.dumps({"requirement_id": "R4", "status": "done", "summary": "ok", "findings": [
            {"criterion": "Learner is notified", "met": True, "explanation": "x",
             "evidence": [{"path": "src/a.js", "line": 99, "note": "made up"}]}]}),
        json.dumps({"requirement_id": "R4", "status": "done", "summary": "ok", "findings": [
            {"criterion": "Learner is notified", "met": True, "explanation": "x",
             "evidence": [{"path": "src/a.js", "line": 11, "note": "notify call"}]}]}),
    ])
    llm = FakeLLM(lambda s, u: next(answers))
    result = check_compliance(llm, req, [chunk])
    assert result.findings[0].evidence[0].line == 11
    assert llm.usage.calls == 2 and "not inside the code excerpts" in llm.prompts[1]


def test_inconsistent_status_is_retried_and_finally_fails():
    req = Requirement(id="R1", title="t", criteria=["c1"])
    from spec2code.models import CodeChunk

    chunk = CodeChunk(path="a.js", start_line=1, end_line=1, name="f", text="x")
    bad = json.dumps({"requirement_id": "R1", "status": "done", "summary": "s",
                      "findings": [{"criterion": "c1", "met": False, "explanation": "e", "evidence": []}]})
    with pytest.raises(LLMError, match="status must be 'missing'"):
        check_compliance(FakeLLM(lambda s, u: bad), req, [chunk])


def test_analyze_writes_report(repo, tmp_path):
    run = tmp_path / "run"
    state = pipeline.analyze(repo, PRD, run, fake())
    assert {rid: r["status"] for rid, r in state["results"].items()}["R5"] == "partial"
    report = (run / "REPORT.md").read_text()
    assert "2 done, 1 partial, 3 missing" in report and "Evidence: `src/" in report
    assert not (run / "approvals.json").exists()  # nothing to approve: Spec2Code never writes code
    assert pipeline.evaluate(run, PRD.parent.parent / "expected_statuses.json")["accuracy"] == 1.0


def test_run_folder_inside_repo_is_refused(repo):
    with pytest.raises(ValueError, match="outside the target repository"):
        pipeline.analyze(repo, PRD, repo / "runs", fake())


def test_scope_guard_on_a_real_branch_flags_shared_code(repo):
    """A human-written branch that also edits the shared HTTP client is rated HIGH from git facts alone."""
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feature"], check=True)
    client = repo / "src/lib/apiClient.js"
    client.write_text(client.read_text().replace("5000", "15000"))
    (repo / "src/models/submission.js").write_text((repo / "src/models/submission.js").read_text() + "\n// page support\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "change"], check=True)
    out = pipeline.scope_only(repo, "main", ["src/models/submission.js"])
    assert "HIGH" in out and "src/lib/apiClient.js" in out and "src/auth/session.js" in out
