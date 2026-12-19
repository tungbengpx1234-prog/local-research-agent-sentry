"""Local research tools with 'baseline' (buggy) and 'fixed' implementations."""

from __future__ import annotations

import ast
import operator
import re
from pathlib import Path
from typing import Any


_ALLOWED_BINOPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_ALLOWED_UNARYOPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _safe_eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        left = _safe_eval_ast(node.left)
        right = _safe_eval_ast(node.right)
        return float(_ALLOWED_BINOPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
        return float(_ALLOWED_UNARYOPS[type(node.op)](_safe_eval_ast(node.operand)))
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def _extract_sections(markdown_text: str) -> dict[str, str]:
    """Split a Markdown document by level-2 headings (## Heading)."""
    sections: dict[str, str] = {}
    current_name = "Introduction"
    buffer: list[str] = []
    for line in markdown_text.splitlines():
        if line.startswith("## "):
            if buffer:
                sections[current_name] = "\n".join(buffer).strip()
            current_name = line[3:].strip()
            buffer = [line]
        else:
            buffer.append(line)
    if buffer:
        sections[current_name] = "\n".join(buffer).strip()
    return sections


class ResearchToolbox:
    """Three local tools: search_docs, read_doc, and calculate.

    In 'baseline' mode, two realistic production bugs are present:
    1. Schema mismatch: search_docs returns 'file_name' with '.md' suffix, while
       read_doc strictly rejects '.md' suffixes and path prefixes; calculate rejects
       currency/comma/percent formatting.
    2. Context bloat: read_doc returns entire raw Markdown documents (including long
       appendices) with no section scoping.
    """

    def __init__(self, corpus_dir: str | Path, mode: str = "fixed") -> None:
        if mode not in {"baseline", "fixed"}:
            raise ValueError(f"Unknown mode: {mode}")
        self.corpus_dir = Path(corpus_dir)
        self.mode = mode

    def get_tool_definitions(self) -> list[dict[str, Any]]:
        if self.mode == "baseline":
            return [
                {
                    "name": "search_docs",
                    "description": "Search local markdown docs by keyword.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Search keywords"},
                            "max_results": {"type": "integer", "default": 3},
                        },
                        "required": ["query"],
                    },
                },
                {
                    "name": "read_doc",
                    "description": "Read a document from the corpus.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "doc_id": {"type": "string", "description": "Document identifier"},
                        },
                        "required": ["doc_id"],
                    },
                },
                {
                    "name": "calculate",
                    "description": "Evaluate a math expression.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "expression": {"type": "string", "description": "Math expression"},
                        },
                        "required": ["expression"],
                    },
                },
            ]

        return [
            {
                "name": "search_docs",
                "description": (
                    "Search local markdown docs. Returns canonical doc_id (without '.md') "
                    "and available section headings so you can read only the needed section."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search keywords"},
                        "max_results": {"type": "integer", "default": 3},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "read_doc",
                "description": (
                    "Read a specific section (or compact excerpt) of a document using doc_id "
                    "from search_docs. Accepts doc_id with or without '.md'."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "doc_id": {"type": "string", "description": "Canonical doc_id from search_docs"},
                        "section": {
                            "type": "string",
                            "description": "Optional ## heading name to read only that section",
                        },
                    },
                    "required": ["doc_id"],
                },
            },
            {
                "name": "calculate",
                "description": (
                    "Safely evaluate an arithmetic expression (+, -, *, /, parentheses). "
                    "Automatically strips '$', commas, and normalizes '%' values."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "expression": {"type": "string", "description": "Arithmetic expression"},
                    },
                    "required": ["expression"],
                },
            },
        ]

    def get_description(self, tool_name: str) -> str:
        for td in self.get_tool_definitions():
            if td["name"] == tool_name:
                return td["description"]
        return ""

    def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "search_docs":
            return self.search_docs(**arguments)
        if tool_name == "read_doc":
            return self.read_doc(**arguments)
        if tool_name == "calculate":
            return self.calculate(**arguments)
        raise ValueError(f"Unknown tool: {tool_name}")

    _STOP_WORDS = {
        "the", "is", "are", "was", "were", "what", "how", "many", "much", "does", "do",
        "with", "for", "from", "that", "this", "and", "or", "of", "in", "on", "to", "per",
        "if", "we", "use", "would", "can", "between", "caused", "including", "calculate",
    }

    def search_docs(self, query: str, max_results: int = 3) -> dict[str, Any]:
        tokens = [
            t for t in re.findall(r"[a-z0-9_]+", query.lower())
            if len(t) >= 3 and t not in self._STOP_WORDS
        ]
        scored: list[tuple[int, Path, str, list[str]]] = []

        for md_path in sorted(self.corpus_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            lower_text = text.lower()
            title = text.splitlines()[0].lstrip("# ").strip() if text else md_path.stem
            lower_title = title.lower()
            sections = [k for k in _extract_sections(text).keys() if k != "Introduction"]
            lower_headings = " ".join(sections).lower()
            score = 0
            for tok in tokens:
                # Cap per-token frequency (BM25-style saturation) so distinct query terms dominate
                body_hits = len(re.findall(rf"\b{re.escape(tok)}\b", lower_text))
                title_hits = len(re.findall(rf"\b{re.escape(tok)}\b", lower_title))
                heading_hits = len(re.findall(rf"\b{re.escape(tok)}\b", lower_headings))
                if body_hits > 0:
                    score += 3 + min(body_hits, 2)
                score += (title_hits * 6) + (heading_hits * 3)
            if md_path.stem.lower() in query.lower():
                score += 10
            if score > 0:
                scored.append((score, md_path, title, sections))

        scored.sort(key=lambda item: (-item[0], item[1].name))
        top = scored[:max_results]

        if self.mode == "baseline":
            return {
                "query": query,
                "results": [
                    {
                        "file_name": path.name,
                        "title": title,
                        "score": score,
                    }
                    for score, path, title, _ in top
                ],
            }

        return {
            "query": query,
            "results": [
                {
                    "doc_id": path.stem,
                    "title": title,
                    "sections": sections,
                    "score": score,
                }
                for score, path, title, sections in top
            ],
        }

    def read_doc(self, doc_id: str, section: str | None = None) -> dict[str, Any]:
        if self.mode == "baseline":
            if doc_id.endswith(".md") or "/" in doc_id:
                raise FileNotFoundError(
                    f"Invalid doc_id '{doc_id}': expected bare doc_id without '.md' or path prefix"
                )
            path = self.corpus_dir / f"{doc_id}.md"
            if not path.exists():
                raise FileNotFoundError(f"Document '{doc_id}' not found in corpus")
            full_text = path.read_text(encoding="utf-8")
            return {"doc_id": doc_id, "content": full_text, "chars": len(full_text)}

        clean_id = Path(doc_id).name
        if clean_id.endswith(".md"):
            clean_id = clean_id[:-3]
        path = self.corpus_dir / f"{clean_id}.md"
        if not path.exists():
            raise FileNotFoundError(f"Document '{clean_id}' not found in corpus")

        full_text = path.read_text(encoding="utf-8")
        sections = _extract_sections(full_text)

        if section:
            for heading, body in sections.items():
                if section.lower() in heading.lower():
                    return {
                        "doc_id": clean_id,
                        "section": heading,
                        "content": body,
                        "chars": len(body),
                    }

        compact_parts = [
            body for heading, body in sections.items() if not heading.lower().startswith("appendix")
        ]
        compact_text = "\n\n".join(compact_parts)
        return {
            "doc_id": clean_id,
            "section": "all_non_appendix",
            "content": compact_text,
            "chars": len(compact_text),
        }

    def calculate(self, expression: str) -> dict[str, Any]:
        expr = expression.strip()
        if self.mode == "baseline":
            if any(ch in expr for ch in ("$", ",", "%")):
                raise ValueError(
                    f"Unsupported formatting characters in expression '{expr}'. "
                    "Use raw numbers only (no '$', ',', or '%')."
                )
        else:
            expr = expr.replace("$", "").replace(",", "")
            expr = re.sub(r"(\d+(?:\.\d+)?)%", r"(\1/100)", expr)

        try:
            tree = ast.parse(expr, mode="eval")
            value = _safe_eval_ast(tree)
        except Exception as exc:
            raise ValueError(f"Cannot evaluate expression '{expression}': {exc}") from exc

        rounded = round(value, 4)
        return {"expression": expression, "normalized": expr, "result": rounded}
