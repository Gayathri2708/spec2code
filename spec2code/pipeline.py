"""The Spec2Code pipeline. Each stage writes plain files in a run folder, so every step is inspectable.

lint-prd -> PRD_REVIEW.md                (requirements -> static checks -> PRD quality agent)
analyze  -> results.json, REPORT.md, TRACEABILITY.md, PRD_REVIEW.md
            (lint PRD -> code search -> judge xN -> verifier -> test search -> traceability agent -> report)
scope    -> scope guard verdict          (git diff + dependency graph; no LLM)
eval     -> EVAL.md: accuracy, precision/recall, confusion matrix, abstentions against a human answer key
eval-suite -> sample + adversarial suites and the regression gate against evals/baseline.json

The stages are plain functions so the sequential runner below and the LangGraph runner (graph.py) share one
implementation. Spec2Code never writes product code: people write the code, Spec2Code checks it.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

from . import workspace as ws
from .agents import lint_requirement
from .assess import DEFAULT_MIN_CONFIDENCE, DEFAULT_SAMPLES, DEFAULT_TEMPERATURE, judge, verify
from .depgraph import build_graph
from .evaluation import SUITES, Suite, gate, load_key, load_trace_key, render_eval, score, score_trace
from .injection import guard, relevant, scan, warning_for_prompt
from .llm import LLM, LLMError, Usage
from .models import Assessment, CodeChunk, InjectionFinding, Requirement, RequirementReview, TraceRow
from .prd import load_prd, static_issues
from .repo import CodeIndex
from .report import render_prd_review, render_report, render_traceability, usage_lines
from .scope_guard import check_scope, explain
from .traceability import trace_requirement


@dataclass
class Settings:
    k: int = 6  # code excerpts per requirement
    samples: int = DEFAULT_SAMPLES  # self-consistency: judge runs per requirement
    temperature: float = DEFAULT_TEMPERATURE  # used only when samples > 1
    min_confidence: float = DEFAULT_MIN_CONFIDENCE
    verify: bool = True
    trace: bool = True
    lint: bool = True


def usage_line(llm: LLM) -> str:
    u = llm.usage
    return (f"{u.calls} LLM calls, {u.retries} retries, {u.prompt_tokens + u.completion_tokens} tokens, "
            f"{u.seconds:.1f}s in the model ({llm.model})")


def provenance(llm: LLM, s: Settings | None = None) -> dict:
    """What it takes to reproduce a run: Spec2Code's own commit, the model, the provider host and every setting.
    `uncommitted_changes` is true when the code that ran differs from that commit."""
    commit = dirty = None
    try:
        commit = ws.git(ws.ROOT, "rev-parse", "HEAD")
        dirty = bool(ws.git(ws.ROOT, "status", "--porcelain"))
    except (ws.GitError, OSError):  # installed from a package, or git is missing
        pass
    return {"commit": commit, "uncommitted_changes": dirty, "model": llm.model,
            "provider": urlparse(llm.base_url).netloc or llm.base_url, "rpm": llm.rpm,
            "max_wait": llm.max_wait, **(asdict(s) if s else {})}


def check_run_dir(repo: Path, run_dir: Path) -> None:
    if repo.resolve() in run_dir.resolve().parents or run_dir.resolve() == repo.resolve():
        raise ValueError("Keep the run folder outside the target repository (it must not be committed or cleaned).")


# ---------- stages ----------

def stage_lint(llm: LLM, reqs: list[Requirement]) -> tuple[dict[str, RequirementReview], dict[str, str]]:
    reviews, failures = {}, {}
    for req in reqs:
        try:
            reviews[req.id] = lint_requirement(llm, req, reqs, static_issues(req))
        except LLMError as e:
            failures[req.id] = str(e)
    return reviews, failures


def stage_search(index: CodeIndex, reqs: list[Requirement], k: int) -> dict[str, list[CodeChunk]]:
    return {req.id: index.evidence_for(req, k=k) for req in reqs}


def stage_scan(chunks: dict[str, list[CodeChunk]]) -> dict[str, list[InjectionFinding]]:
    """Deterministic prompt-injection scan of the excerpts each requirement will be judged on."""
    return {rid: scan(cs) for rid, cs in chunks.items()}


def stage_judge(llm: LLM, reqs: list[Requirement], chunks: dict[str, list[CodeChunk]], s: Settings,
                injections: dict[str, list[InjectionFinding]] | None = None) -> dict[str, Assessment]:
    """Self-consistency judging, then the injection guard (which can send a verdict to a person before the verifier)."""
    out = {}
    for req in reqs:
        found = (injections or {}).get(req.id, [])
        a = judge(llm, req, chunks[req.id], s.samples, s.temperature, s.min_confidence, warning_for_prompt(found))
        out[req.id] = guard(a, found)
    return out


def stage_verify(llm: LLM, reqs: list[Requirement], chunks: dict[str, list[CodeChunk]], assessments: dict[str, Assessment],
                 injections: dict[str, list[InjectionFinding]] | None = None) -> dict[str, Assessment]:
    return {req.id: verify(llm, req, chunks[req.id], assessments[req.id],
                           warning_for_prompt(relevant((injections or {}).get(req.id, []), req.id))) for req in reqs}


def stage_trace(llm: LLM, reqs: list[Requirement], assessments: dict[str, Assessment], index: CodeIndex,
                test_index: CodeIndex) -> tuple[list[TraceRow], dict[str, str]]:
    rows, failures = [], {}
    for req in reqs:
        req_rows, error = trace_requirement(llm, req, assessments[req.id].result, index, test_index)
        rows += req_rows
        if error:
            failures[req.id] = error
    return rows, failures


def stage_report(run_dir: Path, repo: Path, prd_path: Path, llm: LLM, s: Settings, reqs: list[Requirement],
                 chunks: dict[str, list[CodeChunk]], assessments: dict[str, Assessment], rows: list[TraceRow],
                 trace_failures: dict[str, str], reviews: dict[str, RequirementReview] | None,
                 lint_failures: dict[str, str], injections: dict[str, list[InjectionFinding]] | None = None) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "repo": str(repo.resolve()),
        "prd": str(prd_path.resolve()),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": llm.model,
        "settings": asdict(s),
        "run": provenance(llm, s),
        "requirements": [r.model_dump() for r in reqs],
        "results": {rid: a.model_dump() for rid, a in assessments.items()},
        "evidence_files": {rid: sorted({c.path for c in cs}) for rid, cs in chunks.items()},
        "injections": {rid: [f.model_dump() for f in fs] for rid, fs in (injections or {}).items() if fs},
        "traceability": [r.model_dump() for r in rows],
        "trace_failures": trace_failures,
        "prd_review": {rid: {**r.model_dump(), "verdict": r.verdict} for rid, r in (reviews or {}).items()},
        "usage": llm.usage.to_dict(),
        "provider_errors": llm.provider_errors,  # status and rate-limit headers only, never a response body
    }
    (run_dir / "results.json").write_text(json.dumps(state, indent=2))
    usage = usage_lines(llm.usage, llm.model, llm.provider_errors)
    (run_dir / "REPORT.md").write_text(render_report(prd_path.stem, repo.name, reqs, assessments, usage,
                                                     rows if s.trace else None, reviews if s.lint else None))
    if s.trace:
        (run_dir / "TRACEABILITY.md").write_text(render_traceability(prd_path.stem, repo.name, rows, trace_failures))
    if s.lint:
        (run_dir / "PRD_REVIEW.md").write_text(render_prd_review(prd_path.stem, reqs, reviews or {}, lint_failures, usage_line(llm)))
    return state


# ---------- commands ----------

def analyze(repo: Path, prd_path: Path, run_dir: Path, llm: LLM, settings: Settings | None = None,
            only: list[str] | None = None) -> dict:
    s = settings or Settings()
    check_run_dir(repo, run_dir)
    reqs = select(load_prd(prd_path), only)
    index, test_index = CodeIndex(repo), CodeIndex(repo, tests=True)

    reviews, lint_failures = stage_lint(llm, reqs) if s.lint else ({}, {})
    chunks = stage_search(index, reqs, s.k)
    injections = stage_scan(chunks)
    assessments = stage_judge(llm, reqs, chunks, s, injections)
    if s.verify:
        assessments = stage_verify(llm, reqs, chunks, assessments, injections)
    rows, trace_failures = stage_trace(llm, reqs, assessments, index, test_index) if s.trace else ([], {})
    return stage_report(run_dir, repo, prd_path, llm, s, reqs, chunks, assessments, rows, trace_failures,
                        reviews if s.lint else None, lint_failures, injections)


def select(reqs: list[Requirement], only: list[str] | None) -> list[Requirement]:
    if not only:
        return reqs
    known = {r.id for r in reqs}
    unknown = [rid for rid in only if rid not in known]
    if unknown:
        raise ValueError(f"Requirement(s) not in the PRD: {', '.join(unknown)}")
    return [r for r in reqs if r.id in only]


def lint_prd(prd_path: Path, out_dir: Path, llm: LLM) -> dict:
    """Review the PRD itself: vague or untestable criteria, missing edge cases, conflicts, missing scope."""
    out_dir.mkdir(parents=True, exist_ok=True)
    reqs = load_prd(prd_path)
    reviews, failures = stage_lint(llm, reqs)
    state = {"prd": str(prd_path.resolve()), "created": time.strftime("%Y-%m-%d %H:%M:%S"),
             "run": provenance(llm), "reviews": {rid: {**r.model_dump(), "verdict": r.verdict} for rid, r in reviews.items()},
             "failures": failures, "usage": llm.usage.to_dict(), "provider_errors": llm.provider_errors}
    (out_dir / "prd_review.json").write_text(json.dumps(state, indent=2))
    (out_dir / "PRD_REVIEW.md").write_text(render_prd_review(prd_path.stem, reqs, reviews, failures, usage_line(llm)))
    return state


def load_state(run_dir: Path) -> dict:
    return json.loads((run_dir / "results.json").read_text())


def scope_only(repo: Path, base: str, allowed: list[str]) -> str:
    report = check_scope(ws.changed_files(repo, base), allowed, build_graph(repo))
    return explain(report)


def evaluate(run_dir: Path, expected_path: Path, trace_key_path: Path | None = None) -> dict:
    """Score one run against an answer key; writes eval.json and EVAL.md into the run folder.
    If the run has a traceability matrix and a traceability key is given, tested/untested accuracy is scored too."""
    state = load_state(run_dir)
    expected, adversarial = load_key(expected_path)
    result = score(state, expected, adversarial)
    if trace_key_path and Path(trace_key_path).exists() and state.get("traceability"):
        result["traceability"] = score_trace(state["traceability"], load_trace_key(trace_key_path))
    (run_dir / "eval.json").write_text(json.dumps(result, indent=2))
    (run_dir / "EVAL.md").write_text(render_eval({expected_path.stem: result}, state.get("model", "unknown"),
                                                 trace=result.get("traceability"), run=state.get("run")))
    return result


def eval_suite(out_dir: Path, llm: LLM, settings: Settings | None = None, suites: list[Suite] | None = None,
               baseline: dict | None = None) -> dict:
    """Run the suites (default: sample, then adversarial) in the given order, score them and apply the regression gate.
    Each suite's results.json reports that suite's own usage and provider errors; eval.json has the totals."""
    s = settings or Settings(lint=False, trace=False)  # the gate measures verdicts; lint and trace are not scored
    results = {}
    total, errors = Usage(), []
    for suite in suites or SUITES:
        llm.usage, llm.provider_errors = Usage(), []
        state = analyze(suite.repo, suite.prd, out_dir / suite.name, llm, s)
        total.merge(llm.usage)
        errors += [{"suite": suite.name, **e} for e in llm.provider_errors]
        expected, adversarial = load_key(suite.expected)
        results[suite.name] = {**score(state, expected, adversarial), "run": state["run"]}
    llm.usage, llm.provider_errors = total, errors
    run = provenance(llm, s)
    failures, notes = gate(results, baseline or {})
    (out_dir / "eval.json").write_text(json.dumps({"model": llm.model, "settings": asdict(s), "rpm": llm.rpm, "run": run,
                                                   "results": results, "gate_failures": failures,
                                                   "usage": total.to_dict(), "provider_errors": errors}, indent=2))
    (out_dir / "EVAL.md").write_text(render_eval(results, llm.model, failures, run=run) + "\n"
                                     + "\n".join(usage_lines(total, llm.model, errors)) + "\n")
    return {"results": results, "failures": failures, "notes": notes, "settings": asdict(s), "run": run}
