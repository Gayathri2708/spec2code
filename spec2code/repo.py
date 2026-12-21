"""Load a repository, split source files into function-sized chunks, and search them.

Product code and tests are indexed separately: the compliance agent judges product code, and the traceability step
searches tests the same way to find which ones exercise each acceptance criterion.
Search is a small TF-IDF ranker with no external dependencies, so it runs anywhere.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from .models import CodeChunk, Requirement

SOURCE_EXTENSIONS = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py", ".dart"}
SKIP_DIRS = {"node_modules", ".git", "build", "dist", ".dart_tool", "__pycache__", ".venv", "venv"}
BLOCK_START = re.compile(
    r"^\s*(?:async\s+)?function\s+(?P<fn>\w+)"
    r"|^\s*(?:export\s+)?(?:const|let)\s+(?P<var>\w+)\s*=\s*(?:async\s*)?\("
    r"|^\s*(?:async\s+)?def\s+(?P<py>\w+)"
    r"|^\s*class\s+(?P<cls>\w+)"
    r"|^\s*(?:test|it|describe)(?:\.\w+)?\(\s*(?P<q>['\"`])(?P<test>.+?)(?P=q)"  # node:test / jest / mocha blocks
)
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs"}
WORD = re.compile(r"[a-z]+")
STOP = {"the", "a", "an", "and", "or", "is", "are", "be", "to", "of", "in", "on", "for", "with", "as", "it", "if",
        "any", "all", "by", "at", "from", "this", "that", "const", "let", "return", "await", "async", "function",
        "require", "module", "exports", "new"}


def is_test(path: str) -> bool:
    """Test files by convention: a test directory, or *.test.js / *.spec.ts / test_*.py / *_test.dart."""
    parts = path.split("/")
    name = parts[-1]
    return bool(set(parts[:-1]) & TEST_DIRS) or ".test." in name or ".spec." in name or name.startswith("test_") \
        or "_test." in name


# Assertion calls in common test frameworks: node:assert / chai / jest / vitest / tap / pytest / unittest / Dart test.
ASSERTION = re.compile(
    r"\bassert\w*\b"                                  # assert, assert.equal(...), assertEquals, Python assert
    r"|\bexpect\s*\("                                 # jest / chai / Dart expect(...)
    r"|\.should\b"                                     # chai should
    r"|\.to(?:Be|Equal|StrictEqual|Have|Throw|Match|Contain|Reject|Resolve)\w*\s*\("  # jest matchers
    r"|\bt\.(?:is|not|ok|notOk|equal|deepEqual|same|true|false|throws|rejects|match)\s*\("  # tap / ava
    r"|\bpytest\.raises\b"
)


def is_assertion(line: str) -> bool:
    """A line that asserts an outcome, as opposed to setting up data or calling code. Comments never count."""
    stripped = line.strip()
    if not stripped or stripped.startswith(("//", "#", "/*", "*")):
        return False
    return bool(ASSERTION.search(stripped))


def source_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in SOURCE_EXTENSIONS and not (set(path.relative_to(root).parts) & SKIP_DIRS):
            files.append(path)
    return files


def chunk_file(root: Path, path: Path) -> list[CodeChunk]:
    rel = path.relative_to(root).as_posix()
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    starts = []
    for i, line in enumerate(lines):
        m = BLOCK_START.match(line)
        if m:
            name = next(g for g in (m.group("fn"), m.group("var"), m.group("py"), m.group("cls"), m.group("test")) if g)
            starts.append((i, name))
    if not starts:
        return [CodeChunk(path=rel, start_line=1, end_line=max(1, len(lines)), name="(file)", text="\n".join(lines))]

    chunks = []
    if starts[0][0] > 0:  # module header: imports and constants
        head = lines[: starts[0][0]]
        if any(line.strip() for line in head):
            chunks.append(CodeChunk(path=rel, start_line=1, end_line=starts[0][0], name="(module header)", text="\n".join(head)))
    for idx, (start, name) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        chunks.append(CodeChunk(path=rel, start_line=start + 1, end_line=end, name=name, text="\n".join(lines[start:end])))
    return chunks


def tokens(text: str) -> list[str]:
    # split camelCase so "listForAssignment" matches "list", "assignment"
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return [w for w in WORD.findall(spaced.lower()) if w not in STOP and len(w) > 1]


class CodeIndex:
    """`tests=False` indexes product code only; `tests=True` indexes test files only."""

    def __init__(self, root: str | Path, tests: bool = False):
        self.root = Path(root).resolve()
        files = [f for f in source_files(self.root) if is_test(f.relative_to(self.root).as_posix()) == tests]
        self.chunks: list[CodeChunk] = [c for f in files for c in chunk_file(self.root, f)
                                         if not (tests and c.name == "(module header)")]  # imports are not tests
        self._tf = [Counter(tokens(c.name + " " + c.path + " " + c.text)) for c in self.chunks]
        df = Counter(t for tf in self._tf for t in tf)
        n = max(1, len(self.chunks))
        self._idf = {t: math.log(1 + n / d) for t, d in df.items()}

    def search(self, query: str, k: int = 6, prefer_paths: list[str] | None = None) -> list[CodeChunk]:
        q = Counter(tokens(query))
        scored = []
        for chunk, tf in zip(self.chunks, self._tf, strict=True):
            score = sum(q[t] * (1 + math.log(tf[t])) * self._idf.get(t, 0) for t in q if tf[t])
            if prefer_paths and chunk.path in prefer_paths:
                score *= 1.5  # files the PM listed in scope get a boost, not a guarantee
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda s: s[0], reverse=True)
        return [c for _, c in scored[:k]]

    def evidence_for(self, req: Requirement, k: int = 6) -> list[CodeChunk]:
        query = req.title + " " + " ".join(req.criteria)
        return self.search(query, k=k, prefer_paths=req.scope)

    def chunk_at(self, path: str, line: int) -> CodeChunk | None:
        return next((c for c in self.chunks if c.path == path and c.start_line <= line <= c.end_line), None)
