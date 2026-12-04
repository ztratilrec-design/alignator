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
    meta: dict[str, str] = field(default_factory=dict)
    raw_meta: str = ""   # format-specific metadata block, preserved verbatim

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


@dataclass
class BiDoc:
    name: str
    source_lang: str
    target_lang: str
    pairs: list[Pair] = field(default_factory=list)
    description: str = ""
    keywords: list[str] = field(default_factory=list)
    format: str = ""
    header_dirty: bool = False
    # Format-specific container data needed for faithful writing.
    container: dict = field(default_factory=dict)
