# Alignator

Check and correct bilingual alignments: memoQ LiveDocs corpora (`.mqxlz`)
first, later TMX, CSV and other bitext formats.

Status: **Phase 0**. It reads and writes `.mqxlz` files (byte-identical
round trip), runs deterministic alignment checks, writes an HTML review report
and estimates the token cost of an AI ("deep") check. The AI review, the
re-aligner and the editor UI come next. See [docs/DESIGN.md](docs/DESIGN.md).

## Install (Windows, macOS, Linux)

Requires Python 3.10+ and has no other dependencies.

```bash
pip install -e .
```

Or, with [uv](https://docs.astral.sh/uv/):

```bash
uv venv
uv pip install -e ".[dev]"
```

## Use

```bash
alignator info corpus.mqxlz
alignator check corpus.mqxlz                 # writes corpus.report.html
alignator check corpus.mqxlz --json flags.json
alignator estimate corpus.mqxlz              # tokens for an AI deep check, sends nothing
alignator estimate corpus.mqxlz --price-in 1 --price-out 5   # your prices per million tokens
alignator roundtrip corpus.mqxlz             # proves the file is written back unchanged
```

Open the report in any browser. It shows the source and target in two
columns, with tags as chips, `nbsp` in red and spaces as `·`. You can filter by
text (source, target or both), by severity and by issue type, and you can show
neighbouring rows as context. It pages through large files.

## What the checks look for

| Code | Meaning |
|---|---|
| `EMPTY_SOURCE` / `EMPTY_TARGET` | 0:1 or 1:0 link, with a hint about which neighbour it probably belongs to |
| `SHIFT` | Text is probably on the wrong side of a segment boundary: numbers or codes found in a neighbour, or a complementary length imbalance with a neighbour |
| `NUMBERS` | Numbers differ. Number formatting is normalised (1,234.5 = 1 234,5) |
| `TAGS` | Different inline tags |
| `STRUCTURE` | Source and target come from different places in the document (memoQ `structpos`) |
| `LENGTH` | Length ratio outlier for the language pair, learnt from the file itself |
| `ANCHORS` | Acronyms, codes or URLs missing from the target |
| `PUNCT` | `?` or `!` on one side only |

## Tests

```bash
pytest
```

The fixture `tests/fixtures/ecb_gc210625_en_cs.mqxlz` (ECB website, EN→CS)
contains two real misalignments that the tests require the checks to find:
rows 709/710 and rows 739/740.
