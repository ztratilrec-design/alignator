"""Document preview for memoQ bilingual documents.

memoQ keeps a rendering of the original document in skeleton.xml
(<mq:preview>: a base64 ZIP). Its doc.html is the document layout with one
placeholder per paragraph label: <span data-labIdx="7">LAB7</span>. Filling
the placeholders with the current segments (units carry mq:firstlabel) gives a
live preview, like memoQ's "Translation preview", that follows every edit.

The HTML comes from the file, so it is sanitized (no scripts, event
handlers, external resources) and shown in a sandboxed frame.
"""
from __future__ import annotations

import base64
import html
import io
import re
import zipfile

from .model import BiDoc, Tag

_LAB_RE = re.compile(r'<span data-labIdx="(\d+)">LAB\d+</span>')
_WS_RE = re.compile(r"<mq:(startingws|endingws)\b[^>]*?(?:/>|>(.*?)</mq:\1>)", re.S)
_INLINE_RE = re.compile(r"<(bpt|ept|ph|it|x)\b[^>]*?(?:/>|>.*?</\1>)", re.S)
FORMAT_HTML = {"b": "b", "i": "i", "u": "u", "sup": "sup", "sub": "sub", "strong": "b", "em": "i"}

PREVIEW_CSS = """<style>
html{background:#fff;color:#111}
body{margin:16px 22px}
[data-sidx]{cursor:pointer;border-radius:2px}
[data-sidx]:hover{background:rgba(47,125,225,.12)}
[data-sidx].cur{background:#ffe58a;box-shadow:0 0 0 2px #ffe58a}
</style>"""


def template(doc: BiDoc) -> str | None:
    """The sanitized layout template, or None if the file has no preview."""
    if "preview_tpl" in doc.container:
        return doc.container["preview_tpl"]
    tpl = None
    skel = doc.container.get("others", {}).get("skeleton.xml")
    if skel:
        m = re.search(rb"<mq:preview>(.*?)</mq:preview>", skel, re.S)
        if m:
            try:
                z = zipfile.ZipFile(io.BytesIO(base64.b64decode(m.group(1))))
                if "doc.html" in z.namelist():
                    tpl = sanitize(z.read("doc.html").decode("utf-8-sig", "replace"))
            except (zipfile.BadZipFile, ValueError):
                tpl = None
    doc.container["preview_tpl"] = tpl
    return tpl


def sanitize(h: str) -> str:
    h = re.sub(r"<script\b.*?</script\s*>", "", h, flags=re.S | re.I)
    h = re.sub(r"<(base|link|meta|iframe|object|embed|form)\b[^>]*>", "", h, flags=re.I)
    h = re.sub(r"</(iframe|object|embed|form)\s*>", "", h, flags=re.I)
    h = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", h, flags=re.I)
    # keep only inline images; anything else would try to load from the user's disk or the web
    h = re.sub(r"\s(src|href)\s*=\s*(\"(?!data:image/)[^\"]*\"|'(?!data:image/)[^']*')", "", h, flags=re.I)
    h = re.sub(r"url\((?!['\"]?data:image/)[^)]*\)", "none", h, flags=re.I)
    return h


def _ws(p, which: str) -> str:
    for e in getattr(p, "extra", None) or []:
        for m in _WS_RE.finditer(e):
            if m.group(1) == which:
                return html.unescape(_INLINE_RE.sub("", m.group(2) or ""))
    return ""


def _segment_html(tokens: list) -> str:
    out = []
    stack: list[str] = []
    for t in tokens:
        if isinstance(t, str):
            out.append(html.escape(t, quote=False).replace(" ", "&nbsp;"))
        elif isinstance(t, Tag):
            el = FORMAT_HTML.get(t.name)
            if t.kind == "open" and el:
                stack.append(el)
                out.append(f"<{el}>")
            elif t.kind == "close" and el:
                if el in stack:
                    # close anything opened later first, then reopen it
                    later = stack[stack.index(el) + 1:]
                    out.append("".join(f"</{x}>" for x in reversed(later)) + f"</{el}>"
                               + "".join(f"<{x}>" for x in later))
                    stack.remove(el)
            elif t.kind == "ch":
                if t.name == "tab":
                    out.append('<span style="display:inline-block;min-width:2.5em"></span>')
                elif t.name == "nbsp":
                    out.append("&nbsp;")
    out.append("".join(f"</{x}>" for x in reversed(stack)))
    return "".join(out)


def render(doc: BiDoc, side: str = "t") -> str | None:
    tpl = template(doc)
    if tpl is None:
        return None
    by_label: dict[int, list[str]] = {}
    for i, p in enumerate(doc.pairs):
        lab = p.attrs.get("mq:firstlabel")
        if not lab or not lab.isdigit():
            continue
        s = p.target if side == "t" else p.source
        body = _segment_html(s.tokens) if s.present else ""
        piece = (html.escape(_ws(p, "startingws")) + f'<span data-sidx="{i}">{body or "&#8203;"}</span>'
                 + html.escape(_ws(p, "endingws")))
        by_label.setdefault(int(lab), []).append(piece)
    out = _LAB_RE.sub(lambda m: f'<span data-labidx="{m.group(1)}">{"".join(by_label.get(int(m.group(1)), []))}</span>', tpl)
    if "</head>" in out:
        out = out.replace("</head>", PREVIEW_CSS + "</head>", 1)
    else:
        out = PREVIEW_CSS + out
    return out


def comments(p) -> list[dict]:
    """memoQ comments stored in the unit (shown read-only, kept unchanged)."""
    out = []
    for e in ["\n".join(getattr(p, "extra", None) or [])]:
        for m in re.finditer(r"<mq:comment\b([^>]*?)(?:/>|>(.*?)</mq:comment>)", e, re.S):
            attrs = dict(re.findall(r'([\w:.-]+)="([^"]*)"', m.group(1)))
            text = html.unescape(re.sub(r"<[^>]+>", "", m.group(2) or ""))
            who = next((attrs[k] for k in attrs if "creator" in k.lower() or "user" in k.lower()), "")
            out.append({"text": text, "who": html.unescape(who)})
    return out
