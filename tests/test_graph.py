"""LangGraph runner: same results as the sequential pipeline, and a human checkpoint before posting (fake LLM)."""

import subprocess
import warnings

import pytest
from conftest import PRD, answer

from spec2code import pipeline, review
from spec2code.llm import FakeLLM

graph = pytest.importorskip("spec2code.graph", reason="LangGraph not installed (pip install -e '.[graph]')")


def feature_branch(repo):
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feature"], check=True)
    (repo / "test/notify.test.js").write_text("// new test\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "test"], check=True)


def test_graph_has_the_documented_nodes(repo, tmp_path):
    ctx = graph.Context(repo=repo, prd=PRD, run_dir=tmp_path, llm=FakeLLM(answer), settings=pipeline.Settings())
    nodes = set(graph.build(ctx).get_graph().nodes)
    assert {"lint_prd", "search", "judge", "verify", "trace", "report", "review", "human_approval", "post"} <= nodes


def test_graph_and_sequential_runner_give_identical_results(repo, tmp_path):
    seq_llm, graph_llm = FakeLLM(answer), FakeLLM(answer)
    seq = pipeline.analyze(repo, PRD, tmp_path / "seq", seq_llm)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # checkpointing must not warn about the state it stores
        via_graph = graph.analyze(repo, PRD, tmp_path / "graph", graph_llm)
    for key in ("results", "traceability", "prd_review", "injections"):
        assert via_graph[key] == seq[key], key
    assert graph_llm.usage.by_agent == seq_llm.usage.by_agent
    assert (tmp_path / "graph" / "REPORT.md").read_text() == (tmp_path / "seq" / "REPORT.md").read_text()


def test_review_without_post_never_reaches_the_checkpoint(repo, tmp_path, monkeypatch):
    feature_branch(repo)
    monkeypatch.setattr(review, "post_review", lambda *a, **k: pytest.fail("must not post"))
    run = graph.ReviewRun(repo, "main", PRD, tmp_path / "run", FakeLLM(answer), requirements="R4")
    out = run.start()
    assert out["pending"] is None and out["review"]["overall_risk"] == "low"
    assert (tmp_path / "run" / "REVIEW.md").exists()


def test_human_checkpoint_pauses_before_posting_and_respects_the_answer(repo, tmp_path, monkeypatch):
    feature_branch(repo)
    posted = []
    monkeypatch.setattr(review, "post_review", lambda repo, path, pr: posted.append((path, pr)) or "url")

    run = graph.ReviewRun(repo, "main", PRD, tmp_path / "a", FakeLLM(answer), requirements="R4", post=True, pr="7")
    out = run.start()
    assert out["pending"]["question"].startswith("Post REVIEW.md") and out["pending"]["pr"] == "7"
    assert not posted and (tmp_path / "a" / "REVIEW.md").exists()  # paused with the review written, nothing posted
    assert run.resume("no") == {"review": out["review"], "posted": "", "approved": False}
    assert not posted

    run = graph.ReviewRun(repo, "main", PRD, tmp_path / "b", FakeLLM(answer), requirements="R4", post=True, pr="7")
    run.start()
    assert run.resume("yes")["posted"] == "url" and len(posted) == 1 and posted[0][1] == "7"


def test_api_key_is_not_in_the_checkpointed_state(repo, tmp_path):
    llm = FakeLLM(answer)
    llm.api_key = "sk-should-not-be-checkpointed"
    ctx = graph.Context(repo=repo, prd=PRD, run_dir=tmp_path, llm=llm, settings=pipeline.Settings(lint=False, trace=False))
    app = graph.build(ctx)
    config = {"configurable": {"thread_id": "t"}}
    from spec2code.prd import load_prd

    app.invoke({"reqs": load_prd(PRD)}, config)
    assert "sk-should-not-be-checkpointed" not in repr(app.get_state(config).values)


def test_cli_graph_engine_without_a_terminal_does_not_post(repo, tmp_path, monkeypatch, capsys):
    from spec2code import cli

    feature_branch(repo)
    monkeypatch.setattr(cli.LLM, "from_env", classmethod(lambda cls: FakeLLM(answer)))
    monkeypatch.setattr(review, "post_review", lambda *a, **k: pytest.fail("must not post without approval"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    cli.main(["review-pr", "--repo", str(repo), "--prd", str(PRD), "--requirements", "R4", "--run", str(tmp_path / "r"),
              "--engine", "graph", "--post"])
    assert "nothing was posted" in capsys.readouterr().out
