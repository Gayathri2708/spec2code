"""Static dependency graph for JavaScript/TypeScript (require/import) and Python (relative imports).

Used by the scope guard to find which modules depend on a changed file. Facts come from the code, not the LLM.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from pathlib import Path

from .repo import source_files

JS_IMPORT = re.compile(r"""require\(\s*['"](\.{1,2}/[^'"]+)['"]\s*\)|from\s+['"](\.{1,2}/[^'"]+)['"]|import\s+['"](\.{1,2}/[^'"]+)['"]""")
JS_EXTS = ["", ".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx", "/index.js", "/index.ts"]


def _resolve_js(root: Path, from_file: Path, spec: str) -> str | None:
    base = (from_file.parent / spec).resolve()
    for ext in JS_EXTS:
        candidate = Path(str(base) + ext)
        if candidate.is_file():
            try:
                return candidate.relative_to(root).as_posix()
            except ValueError:
                return None
    return None


def build_graph(root: str | Path) -> dict[str, set[str]]:
    """Return {file: set of files it imports}, paths relative to root."""
    root = Path(root).resolve()
    graph: dict[str, set[str]] = defaultdict(set)
    for path in source_files(root):
        rel = path.relative_to(root).as_posix()
        graph.setdefault(rel, set())
        if path.suffix in {".js", ".ts", ".mjs", ".cjs", ".jsx", ".tsx"}:
            for m in JS_IMPORT.finditer(path.read_text(encoding="utf-8", errors="replace")):
                spec = next(g for g in m.groups() if g)
                target = _resolve_js(root, path, spec)
                if target:
                    graph[rel].add(target)
    return dict(graph)


def dependents(graph: dict[str, set[str]], target: str) -> list[str]:
    """All files that directly or indirectly import `target`."""
    reverse: dict[str, set[str]] = defaultdict(set)
    for src, deps in graph.items():
        for dep in deps:
            reverse[dep].add(src)
    seen, queue = set(), deque([target])
    while queue:
        for parent in reverse.get(queue.popleft(), ()):
            if parent not in seen:
                seen.add(parent)
                queue.append(parent)
    seen.discard(target)
    return sorted(seen)
