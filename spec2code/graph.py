"""LangGraph orchestration of the same stages the sequential pipeline runs (optional: pip install -e ".[graph]").

    lint_prd -> search -> judge -> verify -> trace -> report
                                                       |-- (review-pr) --> review -> human_approval -> post
                                                       '-- (analyze)   --> END

Each node calls the stage function from pipeline.py / review.py, so both runners produce identical results.
`human_approval` is a LangGraph interrupt: the graph pauses with REVIEW.md written, and nothing is posted unless a
person resumes it with an explicit "yes". State is checkpointed (in memory by default) so the pause is resumable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict

from . import pipeline, review
from .llm import LLM
from .prd import load_prd
from .repo import CodeIndex

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt
except ImportError as e:  # pragma: no cover - exercised only without the extra
    raise ImportError('LangGraph is not installed. Run: pip install -e ".[graph]"') from e


@dataclass
class Context:
    """Run inputs and heavy objects. Kept out of the checkpointed state on purpose (the LLM holds the API key)."""

    repo: Path
    prd: Path
    run_dir: Path
    llm: LLM
    settings: pipeline.Settings
    only: list[str] | None = None
    # review-pr only
    base: str | None = None
    pr: str | None = None
    post: bool = False
    prep: dict | None = None
    index: CodeIndex = field(init=False)
    test_index: CodeIndex = field(init=False)

    def __post_init__(self) -> None:
        self.index, self.test_index = CodeIndex(self.repo), CodeIndex(self.repo, tests=True)


class FlowState(TypedDict, total=False):
    reqs: list[Any]
    reviews: dict
    lint_failures: dict
    chunks: dict
    injections: dict
    assessments: dict
    rows: list
    trace_failures: dict
    result: dict
    review: dict
    post_approved: bool
    posted: str


def build(ctx: Context, checkpointer=None):
    s = ctx.settings

    def lint_prd(state: FlowState) -> FlowState:
        if not s.lint:
            return {"reviews": {}, "lint_failures": {}}
        reviews, failures = pipeline.stage_lint(ctx.llm, state["reqs"])
        return {"reviews": reviews, "lint_failures": failures}

    def search(state: FlowState) -> FlowState:
        chunks = pipeline.stage_search(ctx.index, state["reqs"], s.k)
        return {"chunks": chunks, "injections": pipeline.stage_scan(chunks)}

    def judge(state: FlowState) -> FlowState:
        return {"assessments": pipeline.stage_judge(ctx.llm, state["reqs"], state["chunks"], s, state["injections"])}

    def verify(state: FlowState) -> FlowState:
        if not s.verify:
            return {}
        return {"assessments": pipeline.stage_verify(ctx.llm, state["reqs"], state["chunks"], state["assessments"],
                                                     state["injections"])}

    def trace(state: FlowState) -> FlowState:
        if not s.trace:
            return {"rows": [], "trace_failures": {}}
        rows, failures = pipeline.stage_trace(ctx.llm, state["reqs"], state["assessments"], ctx.index, ctx.test_index)
        return {"rows": rows, "trace_failures": failures}

    def report(state: FlowState) -> FlowState:
        result = pipeline.stage_report(ctx.run_dir, ctx.repo, ctx.prd, ctx.llm, s, state["reqs"], state["chunks"],
                                       state["assessments"], state["rows"], state["trace_failures"],
                                       state["reviews"] if s.lint else None, state["lint_failures"], state["injections"])
        return {"result": result}

    def review_node(state: FlowState) -> FlowState:
        return {"review": review.finish_review(ctx.repo, ctx.base, ctx.run_dir, ctx.llm.model, s, ctx.prep, state["result"])}

    def human_approval(state: FlowState) -> FlowState:
        answer = interrupt({"question": "Post REVIEW.md as a comment on the pull request?",
                            "review_path": state["review"]["review_path"], "overall_risk": state["review"]["overall_risk"],
                            "pr": ctx.pr})
        return {"post_approved": str(answer).strip().lower() in ("y", "yes", "approve", "true")}

    def post(state: FlowState) -> FlowState:
        if not state.get("post_approved"):
            return {"posted": ""}
        return {"posted": review.post_review(ctx.repo, Path(state["review"]["review_path"]), ctx.pr) or "posted"}

    g = StateGraph(FlowState)
    for name, fn in [("lint_prd", lint_prd), ("search", search), ("judge", judge), ("verify", verify), ("trace", trace),
                     ("report", report), ("review", review_node), ("human_approval", human_approval), ("post", post)]:
        g.add_node(name, fn)
    g.add_edge(START, "lint_prd")
    for a, b in [("lint_prd", "search"), ("search", "judge"), ("judge", "verify"), ("verify", "trace"), ("trace", "report")]:
        g.add_edge(a, b)
    g.add_conditional_edges("report", lambda st: "review" if ctx.prep else END, ["review", END])
    g.add_conditional_edges("review", lambda st: "human_approval" if ctx.post else END, ["human_approval", END])
    g.add_edge("human_approval", "post")
    g.add_edge("post", END)
    return g.compile(checkpointer=checkpointer or MemorySaver())


def analyze(repo: Path, prd: Path, run_dir: Path, llm: LLM, settings: pipeline.Settings | None = None,
            only: list[str] | None = None) -> dict:
    """Same contract as pipeline.analyze, run through LangGraph."""
    pipeline.check_run_dir(repo, run_dir)
    ctx = Context(repo=repo, prd=prd, run_dir=run_dir, llm=llm, settings=settings or pipeline.Settings(), only=only)
    app = build(ctx)
    out = app.invoke({"reqs": pipeline.select(load_prd(prd), only)}, {"configurable": {"thread_id": str(uuid.uuid4())}})
    return out["result"]


class ReviewRun:
    """review-pr through LangGraph. `start()` runs up to the human checkpoint; `resume(answer)` finishes."""

    def __init__(self, repo: Path, base: str, prd: Path, run_dir: Path, llm: LLM, requirements: str | None = None,
                 pr_text: str | None = None, settings: pipeline.Settings | None = None, post: bool = False,
                 pr: str | None = None):
        prep = review.prepare_review(repo, base, prd, run_dir, requirements, pr_text)
        self.ctx = Context(repo=repo, prd=prd, run_dir=run_dir, llm=llm, settings=settings or pipeline.Settings(lint=False),
                           only=prep["ids"], base=base, pr=pr, post=post, prep=prep)
        self.app = build(self.ctx)
        self.config = {"configurable": {"thread_id": str(uuid.uuid4())}}
        self.reqs = [r for r in prep["reqs"] if r.id in prep["ids"]]

    def start(self) -> dict:
        """Returns {"review": ..., "pending": question-or-None}."""
        out = self.app.invoke({"reqs": self.reqs}, self.config)
        pending = out.get("__interrupt__")
        return {"review": out["review"], "pending": pending[0].value if pending else None}

    def resume(self, answer: str) -> dict:
        out = self.app.invoke(Command(resume=answer), self.config)
        return {"review": out["review"], "posted": out.get("posted", ""), "approved": out.get("post_approved", False)}
