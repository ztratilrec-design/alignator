# Alignator

Check and correct bilingual alignments: memoQ LiveDocs corpora (`.mqxlz`)
first, later TMX, CSV and other bitext formats.

Status: **Phase 1 (editor)**. Alignator reads and writes `.mqxlz` files
(byte-identical round trip) and runs deterministic alignment checks. It
includes a **local alignment editor** with memoQ hotkeys, writes an HTML review
report and estimates the token cost of an AI ("deep") check. The AI review and
the re-aligner come next. See [docs/DESIGN.md](docs/DESIGN.md).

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

### Editor

```bash
alignator edit corpus.mqxlz
```

This opens the file in an app-style Edge or Chrome window, or in your default
browser if neither is found. The editor runs only on your computer
(127.0.0.1), and nothing is uploaded. The columns are: row number, source,
link, target, and **issues** (a separate column, so the text flow is not
broken). Edits are written back in memoQ's own format, and the first save
keeps the original as `corpus.mqxlz.bak`.

| Key | Action |
|---|---|
| `Ctrl+T` (or `Alt+T`) | Split the segment at the cursor |
| `Ctrl+J` | Join with the next segment on the same side |
| `Ctrl+L` | Synchro link of the marked source and target (click one of each), or confirm an auto link |
| `Ctrl+O` | Cross link of the marked source and target |
| `Ctrl+R` | Remove the link |
| `Ctrl+M` | Mark as insertion |
| `Ctrl+Shift+C` | Confirm all auto links |
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | Bold / italic / underline (adds a tag pair) |
| `Ctrl+Shift+Space` | Non-breaking space |
| `Enter` / `Esc` | Commit / discard a text edit |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+S` | Save |
| `Alt+↑` / `Alt+↓`, `Tab` | Previous / next row, switch source/target |
| `F8` / `Shift+F8` | Next / previous issue |
| `Ctrl+G`, `Ctrl+F`, `F1` | Go to row, filter, all hotkeys |

The editor also offers: filters on source and/or target text, issue type,
severity and link type; editing of keywords and description; the "Alignment is
finished" checkbox; and batch rules (nbsp *tags* → memoQ nbsp characters,
confirm all).

Browsers keep `Ctrl+T` for a new tab. In the app window it may still be
caught by the browser, which is why `Alt+T` also splits. For a native window
where every hotkey reaches the editor:

```bash
pip install pywebview
```

```bash
alignator edit corpus.mqxlz --window
```

### Report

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

Fixtures (ECB website, EN→CS):

* `ecb_gc210625_en_cs.mqxlz`: the original memoQ alignment, with two real
  misalignments (rows 709/710 and 739/740) that the checks must find.
* `ecb_gc210625_en_cs_v2_memoq_edited.mqxlz`: the same file corrected by hand
  in memoQ (join, synchro link, insertion, split, cross links, "finished").
  `tests/test_ops.py` replays those edits with Alignator and requires the
  identical structure.
