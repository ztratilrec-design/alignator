"""Deterministic alignment checks: no AI, no network, linear time.

Each check looks at one pair (and, for shift detection, its neighbours) and
emits :class:`Flag` objects. The checks are deliberately language-agnostic,
tuned on EN/DE <-> CS, and cheap enough for files of several hundred
thousand pairs.

What they catch well: empty sides, missing/extra numbers, tag differences,
structure changes, length outliers, and shifts betrayed by numbers or
acronyms moving to a neighbouring pair. What they cannot catch: a clause
moved to the neighbouring segment when the lengths still look plausible
and no "hard" token moved. That needs the semantic layers (embeddings,
then an LLM): see docs/DESIGN.md.
"""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field

from ..model import BiDoc, Pair, Side, link_kind

HIGH, MEDIUM, LOW = 3, 2, 1
SEVERITY_NAME = {HIGH: "high", MEDIUM: "medium", LOW: "low"}


@dataclass
class Flag:
    code: str
    severity: int
    message: str
    suggestion: str = ""

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": SEVERITY_NAME[self.severity],
                "message": self.message, "suggestion": self.suggestion}


@dataclass
class PairResult:
    index: int
    flags: list[Flag] = field(default_factory=list)

    @property
    def score(self) -> int:
        return sum(f.severity for f in self.flags)

    @property
    def max_severity(self) -> int:
        return max((f.severity for f in self.flags), default=0)


# ------------------------------------------------------------ extraction
# A number: digits, optionally grouped by . , or (only before exactly three
# digits) a space / NBSP / narrow NBSP. 1,234.5 / 1 234,5 / 1.234,5 all
# normalise to the digit string "12345".
_NUM_RE = re.compile(r"\d+(?:[.,]\d+|[   ]\d{3}(?!\d))*")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+|[\w.+-]+@[\w-]+\.[\w.]+", re.I)
_ACRO_RE = re.compile(r"\b[A-Z][A-Z0-9]*[A-Z][A-Z0-9]*\b")  # ECB, TLTRO, T2S, COVID
_WORD_RE = re.compile(r"\w+", re.U)


# Month names (EN, DE, CS incl. Czech genitive forms) next to a number count
# as that month's number, so "31 December 2012" matches "31. 12. 2012".
_MONTHS = {
    1: "january jan januar jänner leden ledna lednu lednem", 2: "february feb februar únor února únoru únorem",
    3: "march mar märz březen března březnu březnem", 4: "april apr duben dubna dubnu dubnem",
    5: "may mai květen května květnu květnem", 6: "june jun juni červen června červnu červnem",
    7: "july jul juli červenec července červenci červencem", 8: "august aug srpen srpna srpnu srpnem",
    9: "september sep sept září zářím", 10: "october oct oktober říjen října říjnu říjnem",
    11: "november nov listopad listopadu listopadem", 12: "december dec dezember prosinec prosince prosinci prosincem",
}
_MONTH_NUM = {name: str(n) for n, names in _MONTHS.items() for name in names.split()}
_MONTH_RE = re.compile(
    r"(?<=\d)(\.?[ \u00a0]+)(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) + r")\b\.?"
    r"|\b(" + "|".join(sorted(_MONTH_NUM, key=len, reverse=True)) + r")\.?(?=[ \u00a0]+\d)",
    re.I)


def _months_to_numbers(text: str) -> str:
    def rep(m: re.Match) -> str:
        if m.group(2):
            return f"{m.group(1)}{_MONTH_NUM[m.group(2).lower()]}."
        return _MONTH_NUM[m.group(3).lower()]
    return _MONTH_RE.sub(rep, text)


# Number words 2-12 (EN/DE/CS). "one"/"ein"/"jeden" are left out: too often
# pronouns or articles.
_NUM_WORDS = {
    2: "two zwei dva dvě", 3: "three drei tři", 4: "four vier čtyři", 5: "five fünf pět",
    6: "six sechs šest", 7: "seven sieben sedm", 8: "eight acht osm", 9: "nine neun devět",
    10: "ten zehn deset", 11: "eleven elf jedenáct", 12: "twelve zwölf dvanáct",
}
_WORD_NUM = {w: str(n) for n, ws in _NUM_WORDS.items() for w in ws.split()}
_NUMWORD_RE = re.compile(r"\b(" + "|".join(sorted(_WORD_NUM, key=len, reverse=True)) + r")\b", re.I)


def number_words(text: str) -> Counter:
    """Numbers written as words: used only to excuse a digit missing on the
    other side ("5 let" / "five years"), never to raise a flag."""
    return Counter(_WORD_NUM[w.lower()] for w in _NUMWORD_RE.findall(text))


# Numeric dates: 7.6.2013 / 7. 6. 2013 / 7/6/2013 / 2013-06-07 are day, month, year
_DATE_RE = re.compile(r"\b(\d{1,2})\.[ \u00a0]?(\d{1,2})\.[ \u00a0]?(\d{4})\b")


def _norm_num(n: str) -> str:
    d = re.sub(r"\D", "", n)
    return d.lstrip("0") or "0" if len(d) <= 2 else d   # 03 = 3 (days, months)


def numbers(text: str) -> Counter:
    text = _months_to_numbers(text)
    text = _DATE_RE.sub(r"\1 \2 \3", text)
    return Counter(_norm_num(n) for n in _NUM_RE.findall(text))


_CAPS_RUN_RE = re.compile(r"\b[A-Z]{2,}(?:[\s\-–]+[A-Z]{2,})+\b")


def anchors(text: str) -> Counter:
    """Tokens that normally survive translation unchanged."""
    c = Counter(u.rstrip(".,;:)") for u in _URL_RE.findall(text))
    # Runs of capitalised words ("PRESS RELEASE", "PAST MONTH") are headline
    # styling, not acronyms; leave them out. Same for a heading set in capitals
    # (any script, e.g. "ZPRÁVA O VZTAZÍCH").
    letters = [ch for ch in text if ch.isalpha()]
    if letters and sum(ch.isupper() for ch in letters) / len(letters) > 0.6:
        return c
    text = _CAPS_RUN_RE.sub(" ", text)
    c.update(a for a in _ACRO_RE.findall(text) if len(a) >= 2)
    return c


def _is_format(t) -> bool:
    return "ctype" in t.attrs or (t.kind in ("open", "close") and t.content == "{}")


def tag_profile(side: Side) -> Counter:
    """Real tags (markup, placeholders); formatting (bold/italic/underline) is separate."""
    return Counter((t.kind, t.name) for t in side.tags if t.kind != "ch" and not _is_format(t))


def format_profile(side: Side) -> Counter:
    return Counter(t.name for t in side.tags if t.kind == "open" and _is_format(t))


def _fmt(c: Counter) -> str:
    return ", ".join(f"{k}×{v}" if v > 1 else str(k) for k, v in sorted(c.items(), key=str))


def _tagfmt(c: Counter) -> str:
    sym = {"open": "<{}>", "close": "</{}>", "ph": "<{}/>"}
    return ", ".join((sym[k].format(n) + (f"×{v}" if v > 1 else "")) for (k, n), v in sorted(c.items()))


# ------------------------------------------------------------------ main
class Checker:
    def __init__(self, doc: BiDoc, length_z_low: float = 3.0, length_z_medium: float = 5.0,
                 min_len: int = 20):
        self.doc = doc
        self.pairs = doc.pairs          # the live list: edits are seen through it
        self.src, self.tgt, self.src_num, self.tgt_num, self.src_anc, self.tgt_anc = ([] for _ in range(6))
        self._insert_features(0, doc.pairs)
        self.z_low, self.z_med, self.min_len = length_z_low, length_z_medium, min_len
        self._fit_length_model()
        self.results: list[PairResult] = []

    _ARRAYS = ("src", "tgt", "src_num", "tgt_num", "src_anc", "tgt_anc")

    def _insert_features(self, at: int, pairs: list[Pair]) -> None:
        s = [p.source.plain() for p in pairs]
        t = [p.target.plain() for p in pairs]
        cols = (s, t, [numbers(x) for x in s], [numbers(x) for x in t],
                [anchors(x) for x in s], [anchors(x) for x in t])
        for name, col in zip(self._ARRAYS, cols):
            getattr(self, name)[at:at] = col

    def splice(self, lo: int, removed: int, added: int, context: int = 3) -> tuple[int, int]:
        """The doc's units [lo, lo+removed) were replaced by `added` units:
        update features and re-check the affected rows. Returns the range of
        rows whose results were recomputed."""
        for name in self._ARRAYS:
            del getattr(self, name)[lo:lo + removed]
        self._insert_features(lo, self.pairs[lo:lo + added])
        del self.results[lo:lo + removed]
        self.results[lo:lo] = [PairResult(lo + k) for k in range(added)]
        a, b = max(0, lo - context), min(len(self.pairs), lo + added + context)
        for k in range(len(self.results)):
            self.results[k].index = k
        for k in range(a, b):
            self.results[k] = self.check_pair(k)
        return a, b

    # Length model: log(len_t / len_s) is roughly normal for a language
    # pair; median/MAD make it robust to the misalignments we look for.
    def _fit_length_model(self) -> None:
        # learn only from translated pairs: identical source/target (names,
        # numbers, URLs) would make the spread look unrealistically tight
        lr = [math.log(len(t) / len(s)) for s, t in zip(self.src, self.tgt)
              if len(s) >= self.min_len and len(t) >= self.min_len and s.strip() != t.strip()]
        if len(lr) >= 10:
            self.lr_med = statistics.median(lr)
            mad = statistics.median(abs(x - self.lr_med) for x in lr)
            self.lr_sd = max(1.4826 * mad, 0.12)
        else:
            self.lr_med, self.lr_sd = 0.0, 0.25

    def length_z(self, s: str, t: str) -> float | None:
        if len(s.strip()) < self.min_len and len(t.strip()) < self.min_len:
            return None
        ls, lt = max(len(s), 1), max(len(t), 1)
        # Short strings (headings, menu items) vary far more in relative
        # length, so widen the spread for them.
        sd = self.lr_sd * math.sqrt(1 + 40 / min(ls, lt))
        return (math.log(lt / ls) - self.lr_med) / sd

    # ------------------------------------------------------------- checks
    def check_pair(self, i: int) -> PairResult:
        p, s, t = self.pairs[i], self.src[i], self.tgt[i]
        r = PairResult(i)
        f = r.flags
        kind = link_kind(p)
        if kind in ("insertion", "cross"):
            return r   # decided by a person
        if kind == "untranslated":
            return r   # not translated yet: nothing to align
        confirmed = p.attrs.get("mq:type") == "Confirmed"   # alignment confirmed by a person

        if not p.source.present and p.target.present:
            f.append(Flag("EMPTY_SOURCE", HIGH, "Target has no source counterpart (0:1).",
                          self._merge_hint(i, "target")))
            return r
        if not p.target.present and p.source.present:
            f.append(Flag("EMPTY_TARGET", HIGH, "Source has no target counterpart (1:0).",
                          self._merge_hint(i, "source")))
            return r

        sn, tn = self.src_num[i], self.tgt_num[i]
        # Same values, different counts: usually a repeated date part left out
        # in one language ("31. 12. 2025 a 31. 12. 2024" / "31 December 2025 and 2024").
        miss, extra = sn - tn, tn - sn
        if miss or extra:
            if set(sn) == set(tn):
                # Same values, different counts: a repeated day/month left out in one
                # language ("31. 12. 2025 a 31. 12. 2024" / "31 December 2025 and 2024")
                # is fine; a repeated year or amount that went missing is not.
                small = lambda k: len(k) <= 2
                miss = Counter({k: v for k, v in miss.items() if not small(k)})
                extra = Counter({k: v for k, v in extra.items() if not small(k)})
            miss -= number_words(t)
            extra -= number_words(s)
        if miss or extra:
            msg = []
            if miss:
                msg.append(f"missing in target: {_fmt(miss)}")
            if extra:
                msg.append(f"extra in target: {_fmt(extra)}")
            common = sum((sn & tn).values())
            total = max(sum(sn.values()), sum(tn.values()))
            if total and common / total >= 0.5:
                f.append(Flag("NUMBERS", MEDIUM, "Numbers differ – " + "; ".join(msg) +
                              ". Most numbers match, so this may be a translation omission rather than misalignment."))
            else:
                f.append(Flag("NUMBERS", HIGH, "Numbers differ – " + "; ".join(msg) + "."))

        sp, tp = tag_profile(p.source), tag_profile(p.target)
        if sp != tp:
            f.append(Flag("TAGS", MEDIUM, f"Tags differ – source: {_tagfmt(sp) or 'none'}; "
                                          f"target: {_tagfmt(tp) or 'none'}."))
        sf, tf = format_profile(p.source), format_profile(p.target)
        if set(sf) != set(tf):
            names = {"b": "bold", "i": "italic", "u": "underline", "sup": "superscript", "sub": "subscript"}
            fmt = lambda c: ", ".join(names.get(k, k) for k in sorted(c)) or "none"
            f.append(Flag("FORMAT", LOW, f"Formatting differs – source: {fmt(sf)}; target: {fmt(tf)}."))

        if confirmed:
            return r   # the link was confirmed by a person: only content checks apply

        ss, ts = p.source.meta.get("structpos"), p.target.meta.get("structpos")
        if ss and ts and ss != ts:
            f.append(Flag("STRUCTURE", MEDIUM, f"Different document position – source: {ss}; target: {ts}."))

        sa, ta = self.src_anc[i], self.tgt_anc[i]
        miss = sa - ta
        if sum(miss.values()) >= 2:
            # Acronyms are often localised (EU stays EU, but ECB/EZB...), so
            # only flag when most of the source's anchors are missing.
            if sum(miss.values()) / sum(sa.values()) >= 0.5:
                f.append(Flag("ANCHORS", LOW, f"Source codes/acronyms/URLs not found in target: {_fmt(miss)}."))

        z = self.length_z(s, t)
        if z is not None and abs(z) >= self.z_low:
            sev = MEDIUM if abs(z) >= self.z_med else LOW
            way = "longer" if z > 0 else "shorter"
            f.append(Flag("LENGTH", sev, f"Target is unusually {way} than the source (z = {z:+.1f})."))

        if _end_punct(s) != _end_punct(t) and {_end_punct(s), _end_punct(t)} & {"?", "!"}:
            f.append(Flag("PUNCT", LOW, f"Sentence-final punctuation differs ('{_end_punct(s)}' vs '{_end_punct(t)}')."))

        hint = None
        if any(fl.code in ("NUMBERS", "ANCHORS", "LENGTH") for fl in f):
            hint = self._shift_hint(i)
        if not hint:
            hint = self._imbalance_hint(i)
        if hint:
            f.append(Flag("SHIFT", HIGH, hint[0], hint[1]))
        return r

    # ------------------------------------------------------- neighbourhood
    def _orphan_partner(self, i: int, side: str) -> str | None:
        """A one-sided segment next to a one-sided segment of the other
        language (unlinked or marked as insertion) that looks like its
        translation: they probably should be linked."""
        mine = self.tgt[i] if side == "target" else self.src[i]
        my_num = numbers(mine)
        for d in (-1, 1, -2, 2, -3, 3):
            j = i + d
            if not 0 <= j < len(self.pairs):
                continue
            q = self.pairs[j]
            other_side = q.source if side == "target" else q.target
            if q.source.present and q.target.present:
                if abs(d) > 1:
                    break
                continue
            if not other_side.present:
                continue
            other = other_side.plain()
            s, t = (other, mine) if side == "target" else (mine, other)
            z = self.length_z(s, t)
            if z is not None and abs(z) < 2 and numbers(other) == my_num:
                how = "marked as insertion" if link_kind(q) == "insertion" else link_kind(q)
                return (f"Looks like the translation of the {'source' if side == 'target' else 'target'} "
                        f"in row {j + 1} ({how}): link the two (Ctrl+L).")
        return None

    def _merge_hint(self, i: int, side: str) -> str:
        """For a 0:1 / 1:0 item, which neighbour does it most likely belong to?"""
        partner = self._orphan_partner(i, side)
        if partner:
            return partner
        texts = self.tgt if side == "target" else self.src
        other = self.src if side == "target" else self.tgt
        best = None
        for j, label in ((i - 1, "previous"), (i + 1, "next")):
            if not (0 <= j < len(self.pairs)) or not (self.pairs[j].source.present and self.pairs[j].target.present):
                continue
            joined = (texts[j] + " " + texts[i]) if j < i else (texts[i] + " " + texts[j])
            s, t = (other[j], joined) if side == "target" else (joined, other[j])
            z_now = self.length_z(self.src[j], self.tgt[j])
            z_new = self.length_z(s, t)
            if z_new is None or z_now is None:
                continue
            gain = abs(z_now) - abs(z_new)
            # numbers that appear in this orphan and are missing on the neighbour support the merge
            nums_now = self.src_num[j] != self.tgt_num[j]
            nums_new = numbers(s) == numbers(t)
            score = gain + (2 if nums_now and nums_new else 0)
            if best is None or score > best[0]:
                best = (score, label, j, z_now, z_new)
        if best and best[0] > 0.5:
            _, label, j, z_now, z_new = best
            row = j + 1
            return (f"Probably belongs to the {label} pair ({row}): joining the two {side}s brings the "
                    f"length ratio from z = {z_now:+.1f} to z = {z_new:+.1f}.")
        return "Check whether this belongs to a neighbouring pair, or is a genuine omission/addition."

    def _shift_hint(self, i: int) -> tuple[str, str] | None:
        """Do this pair's numbers/anchors fit a neighbour better?"""
        def key(k: int, side: str) -> Counter:
            c = Counter()
            c.update(self.src_num[k] if side == "s" else self.tgt_num[k])
            c.update(self.src_anc[k] if side == "s" else self.tgt_anc[k])
            return c

        s_key = key(i, "s")
        t_key = key(i, "t")
        # what the target lacks; a repeated day/month that exists in the target anyway does not count
        moved = Counter({k: v for k, v in (s_key - t_key).items()
                         if not (k.isdigit() and len(k) <= 2 and k in t_key)})
        # A single lost acronym is weak evidence; demand a number or two tokens.
        if not moved or (sum(moved.values()) < 2 and not (self.src_num[i] - self.tgt_num[i])):
            return None
        n = len(self.pairs)
        for d in (1, -1, 2, -2):
            j = i + d
            if not 0 <= j < n:
                continue
            # source i's hard tokens all found in target j, and not in target i
            if s_key and not (s_key - key(j, "t")) and (s_key - t_key):
                return (f"Source content (numbers/codes) matches the target of pair {j + 1} "
                        f"– possible shift of {d:+d}.",
                        f"Compare with pair {j + 1}; the targets may be offset.")
            # merged neighbour fits: s_i ↔ t_i + t_j
            if s_key and (s_key - t_key) and not (s_key - (t_key + key(j, "t"))) and abs(d) == 1:
                return (f"Part of this source's content appears in the target of pair {j + 1} "
                        f"– possible wrong split between the two.",
                        f"Consider moving text between pairs {i + 1} and {j + 1}.")
        return None

    def _imbalance_hint(self, i: int) -> tuple[str, str] | None:
        """One pair's target too long and its neighbour's too short (or vice
        versa), while the two pairs together have a normal ratio: text has
        probably ended up on the wrong side of a segment boundary."""
        zi = self.length_z(self.src[i], self.tgt[i])
        if zi is None or abs(zi) < 1.5:
            return None
        for j in (i - 1, i + 1):
            if not 0 <= j < len(self.pairs) or not (self.pairs[j].source.present and self.pairs[j].target.present):
                continue
            zj = self.length_z(self.src[j], self.tgt[j])
            if zj is None or zi * zj >= 0 or abs(zj) < 1.5 or max(abs(zi), abs(zj)) < 2.5:
                continue
            a, b = sorted((i, j))
            zc = self.length_z(self.src[a] + " " + self.src[b], self.tgt[a] + " " + self.tgt[b])
            if zc is not None and abs(zc) < 0.6 * min(abs(zi), abs(zj)):
                longer = (i if zi > 0 else j) + 1
                return (f"Length imbalance with pair {j + 1} (z = {zi:+.1f} vs {zj:+.1f}; "
                        f"together {zc:+.1f}): part of a sentence is probably on the wrong side of the boundary.",
                        f"Target of pair {longer} likely contains text that belongs to its neighbour; "
                        f"re-split the targets of pairs {a + 1}–{b + 1}.")
        return None

    def run(self) -> list[PairResult]:
        self.results = [self.check_pair(i) for i in range(len(self.pairs))]
        return self.results


def _end_punct(s: str) -> str:
    s = s.rstrip("  )\"'”“»«")
    return s[-1] if s and s[-1] in ".?!:;" else ""


def check(doc: BiDoc, **kw) -> list[PairResult]:
    return Checker(doc, **kw).run()
