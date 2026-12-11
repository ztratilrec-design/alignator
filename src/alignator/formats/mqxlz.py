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
import uuid
import zipfile
from pathlib import Path

from ..model import BiDoc, Pair, Side, Tag, Token

INNER_NAME = "document.mqxliff"

_UNIT_RE = re.compile(r"<trans-unit\b.*?</trans-unit>", re.S)
_ATTR_RE = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"')
_INLINE_RE = re.compile(r"<(bpt|ept|ph|it|x)\b([^>]*?)(?:/>|>(.*?)</\1>)", re.S)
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
    # memoQ escapes & < > in element content; quotes and apostrophes stay raw
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def escape_tag(s: str) -> str:
    # ...but inside inline tags (<bpt>&lt;a href=&quot;..&quot;&gt;</bpt>) quotes are escaped
    return escape_text(s).replace('"', "&quot;")


def escape_attr(s: str) -> str:
    return escape_text(s).replace('"', "&quot;")


def _attrs(s: str) -> dict[str, str]:
    return {k: unescape(v) for k, v in _ATTR_RE.findall(s)}


# ------------------------------------------------------------- inline tags
_TAGNAME_RE = re.compile(r"\s*<\s*/?\s*([\w:.-]+)")
_HEAD_RE = re.compile(r"<trans-unit\b([^>]*)>")
_HEAD_ID_RE = re.compile(r'^<trans-unit id="[^"]*"')


def _tag_name(content: str) -> str:
    m = _TAGNAME_RE.match(content)
    return m.group(1) if m else ""


CH_NAMES = {"\t": "tab", "\u00a0": "nbsp", "\u00ad": "shy", "\u2011": "nbhy"}
CTYPE_NAMES = {"bold": "b", "italic": "i", "underlined": "u", "superscript": "sup", "subscript": "sub"}
NAME_CTYPES = {"b": "bold", "i": "italic", "u": "underlined", "sup": "superscript", "sub": "subscript"}


def parse_inline(raw: str) -> list[Token]:
    """Turn the raw XML content of <source>/<target> into tokens.

    Two memoQ tag styles occur:
    * HTML/XML documents: <bpt id="1" rid="1">&lt;a href=..&gt;</bpt> … <ept id="2" rid="1">&lt;/a&gt;</ept>
      (pair linked by rid, content is the original markup);
    * Word and other formatted documents: <bpt id="1" ctype="bold">{}</bpt> … <ept id="1">{}</ept>
      (pair linked by id, formatting in ctype), <x id="2" /> for numbered tags shown as {1}.
    """
    tokens: list[Token] = []
    pos = 0
    names: dict[str, str] = {}   # pair key -> name, so an <ept> gets its <bpt>'s name
    for m in _INLINE_RE.finditer(raw):
        if m.start() > pos:
            tokens.append(unescape(raw[pos:m.start()]))
        elem, attr_s, inner = m.group(1), m.group(2), m.group(3) or ""
        attrs = _attrs(attr_s)
        attrs["elem"] = elem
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
            v = unescape(val.group(1)) if val else "ch"
            attrs["val"] = v
            kind, name = "ch", CH_NAMES.get(v, v)
        elif "ctype" in attrs:
            name = CTYPE_NAMES.get(attrs["ctype"], attrs["ctype"])
        elif elem == "x":
            name = "x"
        # pairs are linked by rid (HTML-style tags) or by a shared id (ctype tags);
        # both styles can occur in one segment, so keep the two key spaces apart
        key = ("r" + attrs["rid"]) if "rid" in attrs else ("i" + attrs["id"]) if "id" in attrs else None
        if kind == "open" and key:
            names[key] = name or elem
        elif kind == "close" and not name and key in names:
            name = names[key]
        tokens.append(Tag(kind=kind, name=name or elem, content=content, raw=m.group(0), attrs=attrs))
        pos = m.end()
    if pos < len(raw):
        tokens.append(unescape(raw[pos:]))
    return tokens


_ID_RE = re.compile(r'\bid="(\d+)"')
_RID_RE = re.compile(r'\brid="(\d+)"')


def serialize_inline(tokens: list[Token], style: str = "html") -> str:
    """Serialize tokens. Tags read from a file are re-emitted verbatim. Tags
    without raw XML (new formatting, tags copied from the other side) are
    written in the document's style (see parse_inline) with ids that do not
    collide with the ones already in the segment. A copied tag keeps its
    original id when that id is free, as memoQ matches source and target
    tags by id."""
    used = {int(x) for t in tokens if isinstance(t, Tag) and t.raw for x in _ID_RE.findall(t.raw)[:1]}
    rids = {int(x) for t in tokens if isinstance(t, Tag) and t.raw for x in _RID_RE.findall(t.raw)[:1]}

    def new_id(pref=None) -> int:
        if pref is not None and str(pref).isdigit() and int(pref) not in used:
            used.add(int(pref))
            return int(pref)
        n = max(used, default=0) + 1
        used.add(n)
        return n

    def new_rid() -> int:
        n = max(rids, default=0) + 1
        rids.add(n)
        return n

    stack: list[tuple[str, int, int]] = []   # (pair key, id, rid)
    out = []
    for t in tokens:
        if isinstance(t, str):
            out.append(escape_text(t))
            continue
        if t.raw:
            out.append(t.raw)
            continue
        a = t.attrs
        pk = a.get("pk") or t.name
        ctype = a.get("ctype") or (NAME_CTYPES.get(t.name) if style == "ctype" and t.kind in ("open", "close") else None)
        if "pair" in a:
            id_style = a["pair"] == "id"
        else:
            id_style = style == "ctype" or "ctype" in a
        if t.kind == "ch":
            val = escape_attr(a.get("val", t.name))
            out.append(f'<ph id="{new_id()}">{escape_tag(f"<mq:ch val=\"{val}\" />")}</ph>')
        elif t.kind == "open":
            i = new_id(a.get("id"))
            if id_style:
                stack.append((pk, i, 0))
                ct = f' ctype="{ctype}"' if ctype else ""
                out.append(f'<bpt id="{i}"{ct}>{escape_tag(t.content or "{}")}</bpt>')
            else:
                r = new_rid()
                stack.append((pk, i, r))
                out.append(f'<bpt id="{i}" rid="{r}">{escape_tag(t.content)}</bpt>')
        elif t.kind == "close":
            match = next((x for x in reversed(stack) if x[0] == pk), None)
            if match:
                stack.remove(match)
            if id_style:
                i = match[1] if match else new_id(a.get("id"))
                out.append(f'<ept id="{i}">{escape_tag(t.content or "{}")}</ept>')
            else:
                r = match[2] if match else new_rid()
                out.append(f'<ept id="{new_id(a.get("id"))}" rid="{r}">{escape_tag(t.content)}</ept>')
        elif a.get("elem") == "x":
            out.append(f'<x id="{new_id(a.get("id"))}" />')
        else:
            out.append(f'<ph id="{new_id(a.get("id"))}">{escape_tag(t.content)}</ph>')
    return "".join(out)


# ------------------------------------------------------------------ units
_SIDE_RE = {w: (re.compile(rf"<{w}(?:\s*/>|>(.*?)</{w}>)", re.S),
                re.compile(rf"<mq:{w}meta\b([^>]*)>.*?</mq:{w}meta>", re.S))
            for w in ("source", "target")}
_SP_RE = re.compile(r'<mq:sp\b[^>]*\bpos="(\d+)"')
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
            inner = (w.group(1) or "") if w else ""
            meta[ws] = _ws_text(inner)
            if "<" in inner:   # whitespace wrapped in tags (e.g. bold): keep the XML
                meta["raw_" + ws] = inner
        meta["splitpos"] = [int(x) for x in _SP_RE.findall(raw_meta)]
    return Side(tokens=tokens, meta=meta, raw_meta=raw_meta)


_META_KEYS = ("id", "firstlabel", "lastlabel", "structpos")
_META_SPECIAL = ("startingws", "endingws", "splitpos", "raw_startingws", "raw_endingws")


def _ws_text(inner: str) -> str:
    return unescape(_INLINE_RE.sub("", inner)) if "<" in inner else unescape(inner)


def serialize_meta(side: Side, which: str, nl: str) -> str:
    """memoQ-style <mq:sourcemeta>/<mq:targetmeta> block from side.meta."""
    m = side.meta
    keys = [k for k in _META_KEYS if k in m] + [k for k in m if k not in _META_KEYS and k not in _META_SPECIAL]
    head = " ".join(f'mq:{k}="{escape_attr(str(m[k]))}"' for k in keys)

    def ws(name: str) -> str:
        v = m.get(name, "")
        raw = m.get("raw_" + name)
        if raw is not None and _ws_text(raw) == v:
            return f'<mq:{name} xml:space="preserve">{raw}</mq:{name}>'
        return (f'<mq:{name} xml:space="preserve">{escape_text(v)}</mq:{name}>' if v
                else f'<mq:{name} xml:space="preserve" />')

    sp = m.get("splitpos") or []
    spl = ("<mq:splitposlist>" + "".join(f'<mq:sp pos="{p}" />' for p in sp) + "</mq:splitposlist>"
           if sp else "<mq:splitposlist />")
    return (f"<mq:{which}meta {head}>{ws('startingws')}{nl}{ws('endingws')}{nl}{spl}</mq:{which}meta>")


_TAIL_RE = re.compile(r"</target>|<target\s*/>")
_NOTE_RE = re.compile(r"<note\b[^>]*>(.*?)</note>|<note\b[^>]*/>", re.S)
_META_BLOCK_RE = re.compile(r"<mq:(?:source|target)meta\b.*?</mq:(?:source|target)meta>", re.S)


def parse_unit(unit: str) -> Pair:
    head = _HEAD_RE.match(unit).group(1)
    attrs = _attrs(head)
    p = Pair(
        id=attrs.get("id", ""),
        source=_side(unit, "source"),
        target=_side(unit, "target"),
        attrs=attrs,
        raw=unit,
    )
    # anything else after <target> (bilingual docs: unit-level <mq:endingws>)
    m = _TAIL_RE.search(unit)
    if m:
        tail = _META_BLOCK_RE.sub("", unit[m.end():unit.rindex("</trans-unit>")])
        # comments: XLIFF <note> (memoQ row comments), may span lines
        p.notes = [unescape(n) for n in _NOTE_RE.findall(tail)]
        tail = _NOTE_RE.sub("", tail)
        p.extra = [x for x in re.split(r"\r?\n", tail) if x.strip()]
    return p


def serialize_unit(p: Pair, nl: str, uid: str | None = None, style: str = "html", empty_short: bool = False) -> str:
    attrs = dict(p.attrs)
    attrs["id"] = uid or p.id
    attrs = {"id": attrs.pop("id"), **attrs}
    head = " ".join(f'{k}="{escape_attr(v)}"' for k, v in attrs.items())
    def el(name, side):
        inner = serialize_inline(side.tokens, style)
        # memoQ bilingual documents write an empty (untranslated) target as <target />
        return f"<{name} />" if (not inner and empty_short) else f"<{name}>{inner}</{name}>"
    parts = [f"<trans-unit {head}>", el("source", p.source), el("target", p.target)]
    # memoQ writes the comment right after <target> (seen in bilingual documents)
    parts.extend(f"<note>{escape_text(n)}</note>" for n in getattr(p, "notes", None) or [])
    for side, which in ((p.source, "source"), (p.target, "target")):
        if not side.present or not (side.raw_meta or side.meta.get("id")):
            continue   # bilingual documents have no per-side metadata
        parts.append(side.raw_meta if (side.raw_meta and not side.changed) else serialize_meta(side, which, nl))
    parts.extend(getattr(p, "extra", None) or [])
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
    doc.finished = fa.get("mq:finished", "false").lower() == "true"


def _write_header(prefix: str, doc: BiDoc, nl: str) -> str:
    # memoQ writes <mq:description>text</mq:description> (no xml:space), and an
    # empty keyword list as either <mq:keywords /> or <mq:keywords></mq:keywords>:
    # follow whatever the file already uses
    kw = "".join(f'{nl}<mq:keyword xml:space="preserve">{escape_text(k)}</mq:keyword>' for k in doc.keywords)
    empty_kw = "<mq:keywords></mq:keywords>" if "<mq:keywords></mq:keywords>" in prefix else "<mq:keywords />"
    kw_block = f"<mq:keywords>{kw}</mq:keywords>" if doc.keywords else empty_kw
    old_desc = re.search(r"<mq:description\b([^>]*?)(/?)>", prefix)
    d_attr = old_desc.group(1) if old_desc and old_desc.group(2) == "" else ""
    desc = (f'<mq:description{d_attr}>{escape_text(doc.description)}</mq:description>'
            if doc.description else "<mq:description />")
    fin = "true" if doc.finished else "false"
    prefix = re.sub(r'(<file\b[^>]*?\bmq:finished=")[^"]*"', lambda m: m.group(1) + fin + '"', prefix, count=1)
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
    # alignment: a memoQ LiveDocs alignment pair (links, cross links, insertions)
    # bilingual: a memoQ LiveDocs bilingual document (one unit per segment pair, GUID ids, status)
    flavor = "bilingual" if "BiLingRefDoc" in prefix[:2000] else "alignment"
    head = xml[:200000]
    if 'ctype="' in head:
        style = "ctype"
    elif re.search(r'structpos="html', head) or "&lt;" in head:
        style = "html"
    else:
        style = "ctype"
    doc.container = {"prefix": prefix, "suffix": suffix, "gap": gaps[0] if gaps else nl, "nl": nl,
                     "flavor": flavor, "style": style,
                     "empty_short": bool(re.search(r"<(?:source|target) />", xml[:2000000]))}
    return doc


def dumps(doc: BiDoc) -> str:
    c = doc.container
    nl, gap = c.get("nl", "\r\n"), c.get("gap", "\r\n")
    prefix = _write_header(c["prefix"], doc, nl) if doc.header_dirty else c["prefix"]
    # Alignment files number trans-units 1..n (renumber after structural
    # edits); bilingual documents use GUIDs, which are kept.
    renumber = c.get("flavor", "alignment") == "alignment"
    style = c.get("style", "html")
    parts = []
    for i, p in enumerate(doc.pairs, 1):
        uid = str(i) if renumber else (p.id or str(uuid.uuid4()))
        if p.raw and not p.dirty:
            parts.append(p.raw if p.id == uid else _HEAD_ID_RE.sub(f'<trans-unit id="{uid}"', p.raw, count=1))
        else:
            parts.append(serialize_unit(p, nl, uid, style, c.get("empty_short", False)))
    body = gap.join(parts)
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
