"""Format-neutral bilingual document model.

Every reader produces a :class:`BiDoc`; every writer consumes one. Inline
markup is kept as structured :class:`Tag` tokens, never flattened into text,
so checks can reason about tags and writers can re-emit them faithfully.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Union

TagKind = Literal["open", "close", "ph", "ch"]


@dataclass
class Tag:
    """An inline tag.

    kind  -- open / close (paired tags), ph (standalone tag such as <img/>),
             ch (a special character, e.g. memoQ's non-breaking space).
    name  -- short display name: "a", "span", "img", "nbsp" ...
    content -- the original markup the tag stands for, e.g. '<a href="...">'.
    raw   -- the tag exactly as it appeared in the source file (format
             specific); writers re-emit it unchanged when present.
    """

    kind: TagKind
    name: str
    content: str = ""
    raw: str = ""
    attrs: dict[str, str] = field(default_factory=dict)

    @property
    def is_nbsp(self) -> bool:
        return self.kind == "ch" and self.name == "nbsp"


Token = Union[str, Tag]


@dataclass
class Side:
    """One side (source or target) of an aligned pair."""

    tokens: list[Token] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    raw_meta: str = ""   # format-specific metadata block, preserved verbatim
    changed: bool = False  # tokens or meta changed: re-serialize (raw_meta is stale)

    @property
    def present(self) -> bool:
        """False for the missing side of a one-sided (0:1 / 1:0) unit."""
        return bool(self.tokens) or bool(self.meta.get("id")) or bool(self.raw_meta)

    def plain(self, nbsp: str = " ") -> str:
        """Text without tags; special characters are rendered as text."""
        out = []
        for t in self.tokens:
            if isinstance(t, str):
                out.append(t)
            elif t.is_nbsp:
                out.append(nbsp)
        return "".join(out)

    @property
    def tags(self) -> list[Tag]:
        return [t for t in self.tokens if isinstance(t, Tag)]

    @property
    def is_empty(self) -> bool:
        return not any(isinstance(t, Tag) or t.strip() for t in self.tokens)


@dataclass
class Pair:
    """An aligned unit: n source sentences linked to m target sentences."""

    id: str
    source: Side
    target: Side
    attrs: dict[str, str] = field(default_factory=dict)
    raw: str = ""        # original serialized unit, if read from a file
    dirty: bool = False  # set when the pair was changed and must be re-serialized
    extra: list = field(default_factory=list)  # other unit-level XML, kept verbatim
    notes: list = field(default_factory=list)  # comments (XLIFF <note>, memoQ row comments)

    def copy(self, **changes) -> "Pair":
        """A changed copy (marked dirty) that keeps everything else, comments included."""
        import dataclasses
        changes.setdefault("dirty", True)
        changes.setdefault("extra", list(self.extra))
        changes.setdefault("notes", list(self.notes))
        return dataclasses.replace(self, **changes)


LINK_KINDS = ("auto", "confirmed", "unlinked", "cross", "insertion", "untranslated")


def link_kind(p: "Pair") -> str:
    """How a unit is linked, using memoQ's vocabulary.

    auto       -- both sides, linked by the aligner
    confirmed  -- both sides, link created/confirmed by a person (synchro link)
    unlinked   -- one side only, no link
    cross      -- one side only, cross-linked to a segment in another unit
    insertion  -- one side only, explicitly marked as having no equivalent
    untranslated -- bilingual document row (has a memoQ status) whose target is still empty
    """
    if p.source.present and p.target.present:
        confirmed = p.attrs.get("mq:type") == "Confirmed" or p.attrs.get("mq:status") == "Confirmed"
        return "confirmed" if confirmed else "auto"
    if "mq:status" in p.attrs and p.source.present and not p.target.present:
        return "untranslated"
    cp = p.attrs.get("mq:crosspair")
    if cp:
        own = (p.source if p.source.present else p.target).meta.get("id")
        return "insertion" if cp == own else "cross"
    return "unlinked"


@dataclass
class BiDoc:
    name: str
    source_lang: str
    target_lang: str
    pairs: list[Pair] = field(default_factory=list)
    description: str = ""
    keywords: list[str] = field(default_factory=list)
    format: str = ""
    finished: bool = False   # memoQ "Alignment is finished"
    header_dirty: bool = False
    # Format-specific container data needed for faithful writing.
    container: dict = field(default_factory=dict)
