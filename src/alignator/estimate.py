"""Token estimate for an LLM ("deep", content-aware) alignment check.

Nothing is sent anywhere: this only predicts how big a deep check would be,
so you can decide before spending tokens. Counts are heuristic
(characters per token by language) and typically within about ±30% of
what a Claude or GPT-class tokenizer reports.
"""
from __future__ import annotations

from dataclasses import dataclass

from .check import PairResult
from .model import BiDoc

# Approximate characters per token. Czech and other languages with many
# diacritics tokenize less efficiently than English.
CHARS_PER_TOKEN = {"en": 4.0, "de": 3.5, "fr": 3.6, "es": 3.7, "it": 3.6,
                   "cs": 2.7, "sk": 2.7, "pl": 2.8, "hu": 2.8, "ru": 2.5, "bg": 2.5}
DEFAULT_CPT = 3.2

PROMPT_TOKENS = 900          # instructions + output schema, sent with every request (cacheable)
ROW_OVERHEAD = 10            # row numbers, separators, tag placeholders
OUTPUT_PER_WINDOW = 40       # "no problems" answer / JSON wrapper
OUTPUT_PER_FINDING = 120     # one proposed fix with a short reason


@dataclass
class Estimate:
    scope: str
    rows: int
    windows: int
    input_tokens: int
    cached_prompt_tokens: int
    output_tokens: int

    def cost(self, price_in: float, price_out: float, price_cached: float | None = None) -> float:
        """Prices in your currency per million tokens."""
        pc = price_in if price_cached is None else price_cached
        return (self.input_tokens * price_in + self.cached_prompt_tokens * pc
                + self.output_tokens * price_out) / 1e6


def _cpt(lang: str) -> float:
    return CHARS_PER_TOKEN.get(lang.split("-")[0].lower(), DEFAULT_CPT)


def windows(n: int, results: list[PairResult], scope: str, size: int = 30, context: int = 3) -> list[range]:
    if scope == "all":
        step = size - context
        return [range(a, min(n, a + size)) for a in range(0, n, step)] if n else []
    spans: list[list[int]] = []
    for r in results:
        if not r.flags:
            continue
        a, b = max(0, r.index - context), min(n, r.index + context + 1)
        if spans and a <= spans[-1][1] and b - spans[-1][0] <= size * 2:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    return [range(a, b) for a, b in spans]


def estimate(doc: BiDoc, results: list[PairResult], scope: str = "flagged") -> Estimate:
    n = len(doc.pairs)
    ws = windows(n, results, scope)
    cs, ct = _cpt(doc.source_lang), _cpt(doc.target_lang)
    rows = inp = 0
    for w in ws:
        for i in w:
            p = doc.pairs[i]
            inp += len(p.source.plain()) / cs + len(p.target.plain()) / ct + ROW_OVERHEAD
            inp += 2 * len(p.source.tags) + 2 * len(p.target.tags)
            rows += 1
    flagged = sum(1 for r in results if r.flags)
    findings = flagged if scope == "flagged" else max(flagged, int(n * 0.03))
    out = OUTPUT_PER_WINDOW * len(ws) + OUTPUT_PER_FINDING * findings
    return Estimate(scope=scope, rows=rows, windows=len(ws), input_tokens=int(inp),
                    cached_prompt_tokens=PROMPT_TOKENS * len(ws), output_tokens=int(out))
