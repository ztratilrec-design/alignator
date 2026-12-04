"""memoQ corpus alignment export (.mqxlz) reader and writer.

A .mqxlz is a ZIP holding ``document.mqxliff``: XLIFF 1.2 with memoQ's
``MQXliff-AlignmentRefDoc`` extensions. Every ``<trans-unit>`` is one link
between a source and a target item.

Fidelity strategy: the XML is not parsed into a tree and re-serialized
(that would change quoting, empty-element style, line endings ...). Instead
the file is split into raw pieces; unchanged trans-units are written back
byte for byte and only changed ones (``Pair.dirty``) are re-serialized in
memoQ's own style. Opening and saving an untouched file therefore yields an
identical document.mqxliff.
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from ..model import BiDoc, Pair, Side, Tag, Token

INNER_NAME = "document.mqxliff"

_UNIT_RE = re.compile(r"<trans-unit\b.*?</trans-unit>", re.S)
_ATTR_RE = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"')
_INLINE_RE = re.compile(r"<(bpt|ept|ph|it)\b([^>]*?)(?:/>|>(.*?)</\1>)", re.S)
_ENT_RE = re.compile(r"&(#x[0-9a-fA-F]+|#\d+|lt|gt|amp|quot|apos);")
_ENT = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}


# --------------------------------------------------------------- escaping
def unescape(s: str) -> str:
    if "&" not in s:
        return s
    if "&#" in s:
        def rep(m: re.Match) -> str:
            e = m.group(1)
            if e.startswith("#x"):
                return chr(int(e[2:], 16))
            if e.startswith("#"):
                return chr(int(e[1:]))
            return _ENT[e]
        return _ENT_RE.sub(rep, s)
    # Fast path: str.replace runs in C; &amp; must be last.
    return (s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'").replace("&amp;", "&"))


def escape_text(s: str) -> str:
    # memoQ escapes & < > and " in element content; apostrophes stay raw.
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def escape_attr(s: str) -> str:
    return escape_text(s)


def _attrs(s: str) -> dict[str, str]:
    return {k: unescape(v) for k, v in _ATTR_RE.findall(s)}


# ------------------------------------------------------------- inline tags
_TAGNAME_RE = re.compile(r"\s*<\s*/?\s*([\w:.-]+)")
_HEAD_RE = re.compile(r"<trans-unit\b([^>]*)>")


def _tag_name(content: str) -> str:
    m = _TAGNAME_RE.match(content)
    return m.group(1) if m else ""


def parse_inline(raw: str) -> list[Token]:
    """Turn the raw XML content of <source>/<target> into tokens."""
    tokens: list[Token] = []
    pos = 0
    for m in _INLINE_RE.finditer(raw):
        if m.start() > pos:
            tokens.append(unescape(raw[pos:m.start()]))
        elem, attr_s, inner = m.group(1), m.group(2), m.group(3) or ""
        attrs = _attrs(attr_s)
        content = unescape(inner)
        name = _tag_name(content)
        if elem == "bpt":
            kind = "open"
        elif elem == "ept":
            kind = "close"
        elif elem == "it":
            kind = "close" if attrs.get("pos") == "close" else "open"
        else:
            kind = "ph"
        if name == "mq:ch":
            val = re.search(r'val="([^"]*)"', content)
            kind, name = "ch", (val.group(1) if val else "ch")
        tokens.append(Tag(kind=kind, name=name or elem, content=content, raw=m.group(0), attrs=attrs))
        pos = m.end()
    if pos < len(raw):
        tokens.append(unescape(raw[pos:]))
    return tokens


def serialize_inline(tokens: list[Token]) -> str:
    out = []
    ph_id = 0
    for t in tokens:
        if isinstance(t, str):
            out.append(escape_text(t))
        elif t.raw:
            out.append(t.raw)
        else:
            # A tag created by Alignator itself (e.g. an nbsp from a batch rule).
            ph_id += 1
            if t.kind == "ch":
                content = f'<mq:ch val="{t.name}" />'
            else:
                content = t.content
            elem = {"open": "bpt", "close": "ept"}.get(t.kind, "ph")
            out.append(f'<{elem} id="n{ph_id}">{escape_text(content)}</{elem}>')
    return "".join(out)


# ------------------------------------------------------------------ units
_SIDE_RE = {w: (re.compile(rf"<{w}(?:\s*/>|>(.*?)</{w}>)", re.S),
                re.compile(rf"<mq:{w}meta\b([^>]*)>.*?</mq:{w}meta>", re.S))
            for w in ("source", "target")}
_WS_RE = {w: re.compile(rf"<mq:{w}[^>]*?(?:/>|>(.*?)</mq:{w}>)", re.S) for w in ("startingws", "endingws")}


def _side(unit: str, which: str) -> Side:
    el_re, meta_re = _SIDE_RE[which]
    m = el_re.search(unit)
    inner = (m.group(1) or "") if m else ""
    tokens = parse_inline(inner) if "<" in inner else ([unescape(inner)] if inner else [])
    mm = meta_re.search(unit)
    raw_meta = mm.group(0) if mm else ""
    meta = {}
    if mm:
        meta = {k.removeprefix("mq:"): v for k, v in _attrs(mm.group(1)).items()}
        for ws, r in _WS_RE.items():
            w = r.search(raw_meta)
            meta[ws] = unescape(w.group(1) or "") if w else ""
    return Side(tokens=tokens, meta=meta, raw_meta=raw_meta)


def parse_unit(unit: str) -> Pair:
    head = _HEAD_RE.match(unit).group(1)
    attrs = _attrs(head)
    return Pair(
        id=attrs.get("id", ""),
        source=_side(unit, "source"),
        target=_side(unit, "target"),
        attrs=attrs,
        raw=unit,
    )


def serialize_unit(p: Pair, nl: str) -> str:
    attrs = dict(p.attrs)
    attrs["id"] = p.id
    head = " ".join(f'{k}="{escape_attr(v)}"' for k, v in attrs.items())
    parts = [f"<trans-unit {head}>",
             f"<source>{serialize_inline(p.source.tokens)}</source>",
             f"<target>{serialize_inline(p.target.tokens)}</target>"]
    for side in (p.source, p.target):
        if side.raw_meta and not side.is_empty:
            parts.append(side.raw_meta)
    parts.append("</trans-unit>")
    return nl.join(parts)


# ----------------------------------------------------------------- header
def _parse_header(prefix: str, doc: BiDoc) -> None:
    f = re.search(r"<file\b([^>]*)>", prefix)
    fa = _attrs(f.group(1)) if f else {}
    doc.name = fa.get("original", doc.name)
    doc.source_lang = fa.get("source-language", "")
    doc.target_lang = fa.get("target-language", "")
    doc.keywords = [unescape(k) for k in re.findall(r"<mq:keyword\b[^>]*>(.*?)</mq:keyword>", prefix, re.S)]
    d = re.search(r"<mq:description\b[^>]*?(?:/>|>(.*?)</mq:description>)", prefix, re.S)
    doc.description = unescape(d.group(1) or "") if d else ""


def _write_header(prefix: str, doc: BiDoc, nl: str) -> str:
    kw = "".join(f'{nl}<mq:keyword xml:space="preserve">{escape_text(k)}</mq:keyword>' for k in doc.keywords)
    kw_block = f"<mq:keywords>{kw}</mq:keywords>" if doc.keywords else "<mq:keywords />"
    desc = (f'<mq:description xml:space="preserve">{escape_text(doc.description)}</mq:description>'
            if doc.description else "<mq:description />")
    prefix = re.sub(r"<mq:keywords\b.*?(?:</mq:keywords>|/>)", lambda _: kw_block, prefix, count=1, flags=re.S)
    prefix = re.sub(r"<mq:description\b[^>]*?(?:/>|>.*?</mq:description>)", lambda _: desc, prefix, count=1, flags=re.S)
    return prefix


# ------------------------------------------------------------- public API
def loads(xml: str, name: str = "") -> BiDoc:
    """Parse document.mqxliff text (BOM already removed)."""
    nl = "\r\n" if "\r\n" in xml[:4096] else "\n"
    units = list(_UNIT_RE.finditer(xml))
    if not units:
        raise ValueError("no <trans-unit> elements found: not a memoQ alignment file?")
    prefix = xml[:units[0].start()]
    suffix = xml[units[-1].end():]
    gaps = [xml[a.end():b.start()] for a, b in zip(units, units[1:])]
    doc = BiDoc(name=name, source_lang="", target_lang="", format="mqxlz")
    _parse_header(prefix, doc)
    doc.pairs = [parse_unit(m.group(0)) for m in units]
    doc.container = {"prefix": prefix, "suffix": suffix, "gap": gaps[0] if gaps else nl, "nl": nl}
    return doc


def dumps(doc: BiDoc) -> str:
    c = doc.container
    nl, gap = c.get("nl", "\r\n"), c.get("gap", "\r\n")
    prefix = _write_header(c["prefix"], doc, nl) if doc.header_dirty else c["prefix"]
    body = gap.join(p.raw if (p.raw and not p.dirty) else serialize_unit(p, nl) for p in doc.pairs)
    return prefix + body + c["suffix"]


def read(path: str | Path) -> BiDoc:
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        inner = INNER_NAME if INNER_NAME in names else next(n for n in names if n.endswith(".mqxliff"))
        data = z.read(inner)
        others = {n: z.read(n) for n in names if n != inner}
    bom = data.startswith(b"\xef\xbb\xbf")
    doc = loads(data.decode("utf-8-sig"), name=path.name)
    doc.container.update(bom=bom, inner=inner, others=others, path=str(path))
    return doc


def to_bytes(doc: BiDoc) -> bytes:
    """The serialized document.mqxliff (not zipped)."""
    data = dumps(doc).encode("utf-8")
    return (b"\xef\xbb\xbf" + data) if doc.container.get("bom", True) else data


def write(doc: BiDoc, path: str | Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(doc.container.get("inner", INNER_NAME), to_bytes(doc))
        for n, b in doc.container.get("others", {}).items():
            z.writestr(n, b)
    Path(path).write_bytes(buf.getvalue())
