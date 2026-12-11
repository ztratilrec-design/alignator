"""Alignment editing operations with undo/redo.

The file stores a flat list of units (memoQ trans-units), but an alignment is
really two independent segment sequences plus links between them. Every
operation therefore works on a *window* of units:

1. the window is unpacked into a source sequence and a target sequence of
   :class:`Item` s, each with its link (pair / cross / insertion / none);
2. the operation changes segments and links;
3. :func:`_layout` packs the sequences back into units in memoQ's order
   (linked pairs in order, unlinked and cross-linked segments as one-sided
   units, sources before targets).

Units the operation did not touch keep their original object, so their raw
XML is written back unchanged. Operations never mutate existing Pair/Side
objects; undo simply restores the old slice of units.
"""
from __future__ import annotations

import copy
import getpass
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .model import BiDoc, Pair, Side, Tag, Token, link_kind

USER_NAME = getpass.getuser() if hasattr(getpass, "getuser") else "Alignator"


class OpError(ValueError):
    """An operation that cannot be applied (shown to the user as is)."""


def _now() -> str:
    # memoQ: 2026-12-04T22:36:01.2389758Z (7 fractional digits)
    d = datetime.now(timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond:06d}0Z"


def _new_id() -> str:
    return str(uuid.uuid4())


ATTR_ORDER = ("id", "mq:modifyingusername", "mq:lastmodificationtime", "mq:confidence",
              "mq:crosspair", "mq:splitjoinbyuser", "mq:type")


def _ordered(attrs: dict) -> dict:
    out = {k: attrs[k] for k in ATTR_ORDER if k in attrs}
    out.update({k: v for k, v in attrs.items() if k not in out})
    return out


def _touched(attrs: dict, user: str, **changes) -> dict:
    a = dict(attrs)
    a["mq:modifyingusername"] = user
    a["mq:lastmodificationtime"] = _now()
    for k, v in changes.items():
        key = "mq:" + k
        if v is None:
            a.pop(key, None)
        else:
            a[key] = v
    return _ordered(a)


# ------------------------------------------------------------- token utils
def tok_len(tokens: list[Token]) -> int:
    """Length in memoQ positions: characters, each tag counts as one."""
    return sum(len(t) if isinstance(t, str) else 1 for t in tokens)


def _normalize(tokens: list[Token]) -> list[Token]:
    out: list[Token] = []
    for t in tokens:
        if isinstance(t, str):
            if not t:
                continue
            if out and isinstance(out[-1], str):
                out[-1] += t
                continue
        out.append(t)
    return out


def split_tokens(tokens: list[Token], pos: int) -> tuple[list[Token], list[Token]]:
    a: list[Token] = []
    b: list[Token] = []
    n = 0
    for t in tokens:
        size = len(t) if isinstance(t, str) else 1
        if n + size <= pos:
            a.append(t)
        elif n >= pos:
            b.append(t)
        else:  # split inside a text token
            k = pos - n
            a.append(t[:k])
            b.append(t[k:])
        n += size
    return _normalize(a), _normalize(b)


def _strip_ws(tokens: list[Token], end: bool) -> tuple[list[Token], str]:
    """Remove leading (end=False) or trailing whitespace; return it."""
    tokens = list(tokens)
    idx = -1 if end else 0
    if tokens and isinstance(tokens[idx], str):
        s = tokens[idx]
        core = s.rstrip(" \t\r\n") if end else s.lstrip(" \t\r\n")
        ws = s[len(core):] if end else s[:len(s) - len(core)]
        if core:
            tokens[idx] = core
        else:
            tokens.pop(idx)
        return tokens, ws
    return tokens, ""


def _offset_tags(tokens: list[Token], id_off: int, rid_off: int) -> list[Token]:
    """Renumber tag ids/rids so two joined segments do not collide."""
    if not id_off and not rid_off:
        return tokens
    out: list[Token] = []
    for t in tokens:
        if isinstance(t, Tag) and t.raw:
            raw = re.sub(r'\bid="(\d+)"', lambda m: f'id="{int(m.group(1)) + id_off}"', t.raw, count=1)
            raw = re.sub(r'\brid="(\d+)"', lambda m: f'rid="{int(m.group(1)) + rid_off}"', raw, count=1)
            t = Tag(t.kind, t.name, t.content, raw, dict(t.attrs))
        out.append(t)
    return out


def _max_attr(tokens: list[Token], attr: str) -> int:
    vals = [int(m) for t in tokens if isinstance(t, Tag) and t.raw
            for m in re.findall(rf'\b{attr}="(\d+)"', t.raw)[:1]]
    return max(vals, default=0)


def _side_with(side: Side, **kw) -> Side:
    meta = copy.deepcopy(side.meta)
    tokens = kw.pop("tokens", side.tokens)
    meta.update(kw)
    return Side(tokens=list(tokens), meta=meta, raw_meta="", changed=True)


# ------------------------------------------------------------- the window
@dataclass(eq=False)
class Item:
    side: Side
    which: str               # "s" or "t"
    unit: Pair | None        # unit it was read from
    link: "Link | None" = None
    changed: bool = False


@dataclass(eq=False)
class Link:
    kind: str                # "pair" | "cross" | "ins"
    s: Item | None
    t: Item | None
    unit: Pair | None = None  # original pair unit (reusable if nothing changed)
    confirm: bool = False     # make it a Confirmed (synchro) link
    changed: bool = False


@dataclass
class Window:
    lo: int
    hi: int                    # exclusive
    S: list[Item] = field(default_factory=list)
    T: list[Item] = field(default_factory=list)
    of_unit: dict = field(default_factory=dict)   # (unit index, which) -> Item


def _meta_index(doc: BiDoc) -> dict[str, int]:
    idx = {}
    for i, p in enumerate(doc.pairs):
        for side in (p.source, p.target):
            mid = side.meta.get("id")
            if mid:
                idx[mid] = i
    return idx


def _window(doc: BiDoc, lo: int, hi: int) -> Window:
    """Unpack units[lo:hi], first widening the range so cross links inside it
    have both ends inside it."""
    pairs = doc.pairs
    one_sided = lambda p: not (p.source.present and p.target.present)
    mi = _meta_index(doc) if any(p.attrs.get("mq:crosspair") for p in pairs[max(0, lo - 200):hi + 200]) else {}
    changed = True
    while changed:
        changed = False
        # take in whole runs of one-sided units: memoQ orders each run as
        # "all source segments, then all target segments"
        while lo > 0 and one_sided(pairs[lo - 1]):
            lo -= 1
        while hi < len(pairs) and one_sided(pairs[hi]):
            hi += 1
        for p in pairs[lo:hi]:
            cp = p.attrs.get("mq:crosspair")
            if cp and cp in mi:
                j = mi[cp]
                if j < lo:
                    lo, changed = j, True
                elif j >= hi:
                    hi, changed = j + 1, True
    w = Window(lo, hi)
    by_meta: dict[str, Item] = {}
    pending: list[tuple[Item, str]] = []
    for k in range(lo, hi):
        p = pairs[k]
        items = {}
        for which, side, seq in (("s", p.source, w.S), ("t", p.target, w.T)):
            if side.present:
                it = Item(side, which, p)
                seq.append(it)
                items[which] = it
                w.of_unit[(k, which)] = it
                if side.meta.get("id"):
                    by_meta[side.meta["id"]] = it
        kind = link_kind(p)
        if kind in ("auto", "confirmed"):
            ln = Link("pair", items["s"], items["t"], unit=p, confirm=(kind == "confirmed"))
            items["s"].link = items["t"].link = ln
        elif kind == "insertion":
            it = next(iter(items.values()))
            it.link = Link("ins", it if it.which == "s" else None, it if it.which == "t" else None, unit=p)
        elif kind == "cross":
            pending.append((next(iter(items.values())), p.attrs["mq:crosspair"]))
    for it, partner_id in pending:
        if it.link is not None:
            continue
        other = by_meta.get(partner_id)
        if other is None:  # partner not found: keep the attribute as is
            it.link = Link("cross", it if it.which == "s" else None, it if it.which == "t" else None, unit=it.unit)
            it.link.dangling = partner_id
            continue
        s, t = (it, other) if it.which == "s" else (other, it)
        ln = Link("cross", s, t)
        s.link = t.link = ln
    return w


def _unlink(it: Item) -> None:
    ln = it.link
    if ln is None:
        return
    for x in (ln.s, ln.t):
        if x is not None:
            x.link = None
            x.changed = True


def _replace_item(w: Window, old: Item, new: Item) -> None:
    seq = w.S if old.which == "s" else w.T
    seq[seq.index(old)] = new
    new.link = old.link
    if old.link:
        if old.link.s is old:
            old.link.s = new
        if old.link.t is old:
            old.link.t = new
        old.link.changed = True
        other = old.link.t if old.which == "s" else old.link.s
        if other is not None and other is not new:
            other.changed = True  # its crosspair id changes


def _layout(w: Window, user: str) -> list[Pair]:
    out: list[Pair] = []
    S, T = w.S, w.T
    i = j = 0

    def pair_link(it: Item | None) -> Link | None:
        return it.link if (it is not None and it.link is not None and it.link.kind == "pair") else None

    while i < len(S) or j < len(T):
        s = S[i] if i < len(S) else None
        t = T[j] if j < len(T) else None
        ls, lt = pair_link(s), pair_link(t)
        if s is not None and ls is not None and ls is lt:
            out.append(_make_pair(ls, user))
            i += 1
            j += 1
        elif s is not None and ls is None:
            out.append(_make_single(s, user))
            i += 1
        elif t is not None and lt is None:
            out.append(_make_single(t, user))
            j += 1
        else:
            raise OpError("These links would cross each other. Use a cross link (Ctrl+O) instead.")
    return out


def _make_pair(ln: Link, user: str) -> Pair:
    u = ln.unit
    s, t = ln.s, ln.t
    if (u is not None and u.source is s.side and u.target is t.side and not ln.changed
            and not s.changed and not t.changed and ln.confirm == (link_kind(u) == "confirmed")):
        return u
    if u is not None and u.source.present and u.target.present:
        base = dict(u.attrs)
    else:
        base = {"id": "", "mq:confidence": "0", "mq:splitjoinbyuser": "false", "mq:type": "Confirmed"}
    base.pop("mq:crosspair", None)
    attrs = _touched(base, user, type="Confirmed" if ln.confirm else base.get("mq:type", "Auto"))
    if not (u is not None and u.source.present and u.target.present) or getattr(ln, "manual", False):
        attrs["mq:confidence"] = "0"   # a link made by a person (as memoQ writes it)
    keep = u if (u is not None and u.source.present and u.target.present) else None
    return Pair(id=base.get("id", ""), source=s.side, target=t.side, attrs=_ordered(attrs),
                raw=u.raw if u is not None else "", dirty=True,
                extra=list(keep.extra) if keep else [], notes=list(keep.notes) if keep else [])


def _make_single(it: Item, user: str) -> Pair:
    ln = it.link
    if ln is None:
        kind, cp = "unlinked", None
    elif ln.kind == "ins":
        kind, cp = "insertion", it.side.meta.get("id")
    else:
        kind = "cross"
        other = ln.t if it.which == "s" else ln.s
        cp = other.side.meta.get("id") if other is not None else getattr(ln, "dangling", None)
    u = it.unit
    if (u is not None and not it.changed and not (u.source.present and u.target.present)
            and (u.source if it.which == "s" else u.target) is it.side
            and link_kind(u) == kind and u.attrs.get("mq:crosspair") == cp):
        return u
    base = {"id": "", "mq:confidence": "0", "mq:splitjoinbyuser": "false"}
    if u is not None and not (u.source.present and u.target.present):
        base = dict(u.attrs)
        base["mq:confidence"] = base.get("mq:confidence", "0")
    attrs = _touched(base, user, crosspair=cp, type="Auto" if kind == "unlinked" else "CrossLink")
    if u is not None and u.source.present and u.target.present:
        attrs["mq:confidence"] = "0"
    src, tgt = (it.side, Side()) if it.which == "s" else (Side(), it.side)
    # a comment stays with the segment it came from (the source side of a former pair)
    carry = u is not None and (it.which == "s" or not u.source.present) and u.notes
    return Pair(id="", source=src, target=tgt, attrs=attrs, dirty=True, notes=list(u.notes) if carry else [])


# ---------------------------------------------------------------- editor
@dataclass
class Change:
    lo: int
    old: list[Pair]
    new: list[Pair]


class Editor:
    """Applies operations to a BiDoc and keeps an undo/redo history."""

    def __init__(self, doc: BiDoc, user: str | None = None):
        self.doc = doc
        self.user = user or USER_NAME
        self.undo_stack: list[tuple[str, list[Change], dict | None]] = []
        self.redo_stack: list[tuple[str, list[Change], dict | None]] = []
        self.listeners = []   # callables(changes) to keep derived data (checks) in sync
        self.saved_depth = 0
        self.flavor = doc.container.get("flavor", "alignment")

    def _structural(self, what: str) -> None:
        if self.flavor == "bilingual":
            raise OpError(f"{what} is not available for memoQ bilingual documents (memoQ does not offer "
                          "it there either). Join (Ctrl+J) and text edits are available.")

    def _set_status(self, k: int, status: str) -> Change | None:
        p = self.doc.pairs[k]
        if p.attrs.get("mq:status") == status:
            return None
        attrs = _touched(p.attrs, self.user)
        attrs["mq:status"] = status
        return Change(k, [p], [p.copy(attrs=attrs)])

    # ----------------------------------------------------------- plumbing
    def _apply(self, changes: list[Change]) -> None:
        for c in changes:
            self.doc.pairs[c.lo:c.lo + len(c.old)] = c.new
        for fn in self.listeners:
            fn(changes)

    def _commit(self, label: str, changes: list[Change], header: dict | None = None) -> dict:
        changes = [c for c in changes
                   if not (len(c.old) == len(c.new) and all(a is b for a, b in zip(c.old, c.new)))]
        if not changes and header is None:
            raise OpError("Nothing to change.")
        self._apply(changes)
        self.undo_stack.append((label, changes, header))
        self.redo_stack.clear()
        return self._result(label, changes)

    def _result(self, label: str, changes: list[Change]) -> dict:
        if not changes:
            return {"op": label, "lo": 0, "removed": 0, "added": 0, "total": len(self.doc.pairs)}
        lo = min(c.lo for c in changes)
        return {"op": label, "lo": lo, "removed": sum(len(c.old) for c in changes),
                "added": sum(len(c.new) for c in changes), "total": len(self.doc.pairs)}

    def undo(self) -> dict:
        if not self.undo_stack:
            raise OpError("Nothing to undo.")
        label, changes, header = self.undo_stack.pop()
        inv = [Change(c.lo, c.new, c.old) for c in reversed(changes)]
        self._apply(inv)
        if header:
            self._set_header(header["old"])
        self.redo_stack.append((label, changes, header))
        return self._result("undo " + label, inv)

    def redo(self) -> dict:
        if not self.redo_stack:
            raise OpError("Nothing to redo.")
        label, changes, header = self.redo_stack.pop()
        self._apply(changes)
        if header:
            self._set_header(header["new"])
        self.undo_stack.append((label, changes, header))
        return self._result("redo " + label, changes)

    @property
    def modified(self) -> bool:
        return len(self.undo_stack) != self.saved_depth

    def _windowed(self, label: str, lo: int, hi: int, fn) -> dict:
        w = _window(self.doc, lo, hi)
        fn(w)
        new = _layout(w, self.user)
        return self._commit(label, [Change(w.lo, self.doc.pairs[w.lo:w.hi], new)])

    def _item(self, w: Window, i: int, which: str) -> Item:
        it = w.of_unit.get((i, which))
        if it is None:
            raise OpError(f"Row {i + 1} has no {'source' if which == 's' else 'target'} segment.")
        return it

    # --------------------------------------------------------- operations
    def split(self, i: int, which: str, pos: int) -> dict:
        """Ctrl+T: split a segment at position pos (characters, tags count 1)."""
        self._structural("Split")
        def fn(w: Window):
            it = self._item(w, i, which)
            toks = it.side.tokens
            if not 0 < pos < tok_len(toks):
                raise OpError("Put the cursor inside the segment text to split it.")
            a, b = split_tokens(toks, pos)
            a, a_ws = _strip_ws(a, end=True)
            b, b_ws = _strip_ws(b, end=False)
            if not a or not b:
                raise OpError("Nothing to split off at this position.")
            m = it.side.meta
            first = _side_with(it.side, tokens=a, id=_new_id(), endingws=a_ws,
                               splitpos=list(m.get("splitpos") or []) + [pos])
            second = _side_with(it.side, tokens=b, id=_new_id(), startingws=b_ws,
                                endingws=m.get("endingws", ""), splitpos=[])
            if "startingws" in m:
                first.meta["startingws"] = m["startingws"]
            na, nb = Item(first, which, it.unit, changed=True), Item(second, which, None, changed=True)
            _replace_item(w, it, na)
            seq = w.S if which == "s" else w.T
            seq.insert(seq.index(na) + 1, nb)
        return self._windowed("split", i, i + 1, fn)

    def join(self, i: int, which: str) -> dict:
        """Ctrl+J: join a segment with the next segment on the same side."""
        if self.flavor == "bilingual":
            return self._join_bilingual(i)
        side_of = (lambda p: p.source) if which == "s" else (lambda p: p.target)
        other_of = (lambda p: p.target) if which == "s" else (lambda p: p.source)
        p = self.doc.pairs[i]
        if side_of(p).present and not other_of(p).present and i + 1 < len(self.doc.pairs):
            # A half row followed by the complementary half row (source-only above
            # target-only, or the reverse): join the two halves into one row, the
            # same as Ctrl+J from the empty cell.
            q = self.doc.pairs[i + 1]
            if other_of(q).present and not side_of(q).present:
                s_i, t_i = (i, i + 1) if which == "s" else (i + 1, i)
                res = self.link(s_i, t_i)
                res["op"] = "join"
                return res
        if not side_of(p).present:
            # Cursor on an empty cell: join this half row with the neighbouring
            # half row that has the missing side (source-only + target-only -> one row).
            if not other_of(p).present:
                raise OpError("There is no segment in this row.")
            for j in (i + 1, i - 1):
                if 0 <= j < len(self.doc.pairs):
                    q = self.doc.pairs[j]
                    if side_of(q).present and not other_of(q).present:
                        s_i, t_i = (j, i) if which == "s" else (i, j)
                        res = self.link(s_i, t_i)
                        res["op"] = "join"
                        return res
            raise OpError("Nothing to join: the neighbouring rows are not half rows with the missing "
                          "segment. Put the cursor on a segment to join it with the next one.")
        j = next((k for k in range(i + 1, len(self.doc.pairs)) if side_of(self.doc.pairs[k]).present), None)
        if j is None:
            raise OpError("There is no next segment to join with.")

        def fn(w: Window):
            a, b = self._item(w, i, which), self._item(w, j, which)
            id_off, rid_off = _max_attr(a.side.tokens, "id"), _max_attr(a.side.tokens, "rid")
            ws = a.side.meta.get("endingws", "") + b.side.meta.get("startingws", "")
            tokens = _normalize(list(a.side.tokens) + [ws] + _offset_tags(b.side.tokens, id_off, rid_off))
            ma, mb = a.side.meta, b.side.meta
            joined = _side_with(a.side, tokens=tokens, id=_new_id(), endingws=mb.get("endingws", ""))
            if "lastlabel" in mb:
                joined.meta["lastlabel"] = mb["lastlabel"]
            # The joined segment keeps the first segment's link; if it had
            # none, it takes over the second segment's link.
            keep_b_link = a.link is None and b.link is not None
            if not keep_b_link:
                _unlink(b)
            ln_b = b.link
            seq = w.S if which == "s" else w.T
            na = Item(joined, which, a.unit, changed=True)
            _replace_item(w, a, na)
            if keep_b_link:
                na.link = ln_b
                if ln_b.s is b:
                    ln_b.s = na
                if ln_b.t is b:
                    ln_b.t = na
                ln_b.changed = True
                # place the joined segment where the linked one was, so the
                # link keeps its position relative to other links
                seq.remove(na)
                seq[seq.index(b)] = na
            else:
                seq.remove(b)
        return self._windowed("join", min(i, j), max(i, j) + 1, fn)

    def _join_bilingual(self, i: int) -> dict:
        """Join row i with row i+1 in a memoQ bilingual document, as memoQ does:
        one unit with a new id; source and target each joined with the
        whitespace stored between the two units; labels first..last; the
        outer whitespace and comments of both units are kept."""
        if i + 1 >= len(self.doc.pairs):
            raise OpError("There is no next row to join with.")
        a, b = self.doc.pairs[i], self.doc.pairs[i + 1]
        ws_re = re.compile(r"<mq:(startingws|endingws)\b[^>]*?(?:/>|>(.*?)</mq:\1>)", re.S)

        def ws(p, which):
            for e in p.extra:
                m = ws_re.search(e)
                if m and m.group(1) == which:
                    return e, re.sub(r"<[^>]+>", "", m.group(2) or "").replace("&amp;", "&")
            return None, ""

        a_end_raw, a_end = ws(a, "endingws")
        b_start_raw, b_start = ws(b, "startingws")
        gap = a_end + b_start

        def joined(x, y):
            return _normalize(list(x.tokens) + [gap] + _offset_tags(y.tokens, _max_attr(x.tokens, "id"),
                                                                     _max_attr(x.tokens, "rid")))

        src = Side(tokens=joined(a.source, b.source), meta=dict(a.source.meta), changed=True)
        tgt = Side(tokens=joined(a.target, b.target), meta=dict(a.target.meta), changed=True)
        a_start_raw, _ = ws(a, "startingws")
        b_end_raw, _ = ws(b, "endingws")
        others = [e for e in a.extra + b.extra if not ws_re.search(e)]
        extra = [e for e in (a_start_raw, b_end_raw) if e] + others
        attrs = dict(a.attrs)
        attrs["id"] = _new_id()
        if "mq:lastlabel" in b.attrs:
            attrs["mq:lastlabel"] = b.attrs["mq:lastlabel"]
        if a.attrs.get("mq:status") != b.attrs.get("mq:status"):
            attrs["mq:status"] = "NotConfirmed"
        attrs = _touched(attrs, self.user)
        notes = ["\n".join(a.notes + b.notes)] if (a.notes or b.notes) else []
        new = Pair(id=attrs["id"], source=src, target=tgt, attrs=attrs, dirty=True, extra=extra, notes=notes)
        return self._commit("join", [Change(i, [a, b], [new])])

    def link(self, i_s: int, i_t: int, kind: str = "pair") -> dict:
        """Ctrl+L (synchro link / confirm) and Ctrl+O (cross link)."""
        if self.flavor == "bilingual":
            if kind == "pair" and i_s == i_t:
                c = self._set_status(i_s, "Confirmed")
                if c is None:
                    raise OpError("This segment is already confirmed.")
                return self._commit("confirm", [c])
            self._structural("Linking segments of different rows")
        def fn(w: Window):
            s, t = self._item(w, i_s, "s"), self._item(w, i_t, "t")
            if kind == "pair" and s.link is not None and s.link is t.link and s.link.kind == "pair":
                if s.link.confirm:
                    raise OpError("This link is already confirmed.")
                s.link.confirm = True
                s.link.changed = True
                s.link.manual = True
                return
            _unlink(s)
            _unlink(t)
            ln = Link("pair" if kind == "pair" else "cross", s, t, confirm=True, changed=True)
            s.link = t.link = ln
            s.changed = t.changed = True
        return self._windowed("cross link" if kind == "cross" else "link", min(i_s, i_t), max(i_s, i_t) + 1, fn)

    def unlink(self, i: int, which: str) -> dict:
        """Ctrl+R: remove the link of a segment (pair, cross link or insertion)."""
        self._structural("Removing a link")
        def fn(w: Window):
            it = self._item(w, i, which)
            if it.link is None:
                raise OpError("This segment has no link.")
            _unlink(it)
        return self._windowed("remove link", i, i + 1, fn)

    def insertion(self, i: int, which: str) -> dict:
        """Mark a segment as an insertion (no equivalent in the other language)."""
        self._structural("Marking an insertion")
        def fn(w: Window):
            it = self._item(w, i, which)
            if it.link is not None and it.link.kind == "ins":
                raise OpError("Already marked as insertion.")
            _unlink(it)
            it.link = Link("ins", it if which == "s" else None, it if which == "t" else None, changed=True)
            it.changed = True
        return self._windowed("insertion", i, i + 1, fn)

    def confirm_all(self) -> dict:
        """Ctrl+Shift+C: turn all automatic links into confirmed links."""
        if self.flavor == "bilingual":
            changes = [c for k in range(len(self.doc.pairs)) if (c := self._set_status(k, "Confirmed"))]
            return self._commit("confirm all", changes)
        changes = []
        for k, p in enumerate(self.doc.pairs):
            if link_kind(p) == "auto":
                np = p.copy(attrs=_touched(p.attrs, self.user, type="Confirmed"))
                changes.append(Change(k, [p], [np]))
        return self._commit("confirm all", changes)

    def edit(self, i: int, which: str, tokens: list[Token]) -> dict:
        """Change the text (and inline tags) of a segment."""
        p = self.doc.pairs[i]
        side = p.source if which == "s" else p.target
        if not side.present and not (which == "t" and link_kind(p) == "untranslated"):
            raise OpError("There is no segment here to edit.")
        tokens = _normalize(tokens)
        if tokens == side.tokens:
            raise OpError("Nothing to change.")
        ns = Side(tokens=tokens, meta=side.meta, raw_meta=side.raw_meta, changed=side.changed)
        np = p.copy(source=ns if which == "s" else p.source, target=ns if which == "t" else p.target,
                    attrs=_touched(p.attrs, self.user))
        return self._commit("edit", [Change(i, [p], [np])])

    def set_comment(self, i: int, text: str) -> dict:
        """Add, change or (empty text) delete the comment of a row. memoQ keeps
        one comment per row and stamps the row with user and time."""
        p = self.doc.pairs[i]
        text = text.strip("\r\n")
        notes = [text] if text.strip() else []
        if notes == p.notes:
            raise OpError("Nothing to change.")
        return self._commit("comment", [Change(i, [p], [p.copy(notes=notes, attrs=_touched(p.attrs, self.user))])])

    def nbsp_to_char(self, rows: list[int] | None = None) -> dict:
        """Batch rule: memoQ nbsp *tags* (from HTML &nbsp;) -> the memoQ nbsp
        character (U+00A0), as with Ctrl+Shift+Space in memoQ."""
        changes = []
        idx = rows if rows is not None else range(len(self.doc.pairs))
        for k in idx:
            p = self.doc.pairs[k]
            sides = []
            hit = False
            for side in (p.source, p.target):
                if any(isinstance(t, Tag) and t.is_nbsp for t in side.tokens):
                    hit = True
                    toks = _normalize([" " if isinstance(t, Tag) and t.is_nbsp else t for t in side.tokens])
                    side = Side(tokens=toks, meta=side.meta, raw_meta=side.raw_meta)
                sides.append(side)
            if hit:
                np = p.copy(source=sides[0], target=sides[1], attrs=_touched(p.attrs, self.user))
                changes.append(Change(k, [p], [np]))
        if not changes:
            raise OpError("No nbsp tags found.")
        return self._commit("nbsp tags → nbsp characters", changes)

    # ------------------------------------------------------------ header
    def _header(self) -> dict:
        d = self.doc
        return {"finished": d.finished, "keywords": list(d.keywords), "description": d.description}

    def _set_header(self, h: dict) -> None:
        self.doc.finished = h["finished"]
        self.doc.keywords = list(h["keywords"])
        self.doc.description = h["description"]
        self.doc.header_dirty = True

    def set_header(self, **kw) -> dict:
        old = self._header()
        new = {**old, **{k: v for k, v in kw.items() if v is not None}}
        if new == old:
            raise OpError("Nothing to change.")
        self._set_header(new)
        return self._commit("metadata", [], {"old": old, "new": new})
