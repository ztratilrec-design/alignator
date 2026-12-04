"""Self-contained HTML report: two-column view with flags, filters, paging."""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path

from ..check import PairResult
from ..model import BiDoc, Tag


def _tokens(side) -> list:
    return [t if isinstance(t, str) else [t.kind, t.name, t.content] for t in side.tokens]


def build(doc: BiDoc, results: list[PairResult], max_full: int = 20000, context: int = 3) -> str:
    n = len(doc.pairs)
    if n <= max_full:
        keep = range(n)
        note = ""
    else:
        idx = set()
        for r in results:
            if r.flags:
                idx.update(range(max(0, r.index - context), min(n, r.index + context + 1)))
        keep = sorted(idx)
        note = (f"Large file: the report contains only flagged rows with {context} rows of context "
                f"({len(keep)} of {n} rows).")
    rows = []
    for i in keep:
        p = doc.pairs[i]
        rows.append({
            "id": p.id,
            "s": _tokens(p.source),
            "t": _tokens(p.target),
            "f": [[f.code, f.severity, f.message, f.suggestion] for f in results[i].flags],
            "sp": p.source.meta.get("structpos") or p.target.meta.get("structpos") or "",
        })
    data = {"name": doc.name, "source_lang": doc.source_lang, "target_lang": doc.target_lang,
            "description": doc.description, "keywords": doc.keywords, "total": n, "rows": rows, "note": note}
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    tpl = resources.files(__package__).joinpath("template.html").read_text(encoding="utf-8")
    return tpl.replace("/*DATA*/", blob).replace("<title>Alignator report</title>",
                                                    f"<title>Alignator – {_esc(doc.name)}</title>")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write(doc: BiDoc, results: list[PairResult], path: str | Path, **kw) -> None:
    Path(path).write_text(build(doc, results, **kw), encoding="utf-8")
