# Alignator

Check and correct bilingual alignments: memoQ LiveDocs corpora (`.mqxlz`)
first, later TMX, CSV and other bitext formats.

Status: **Phase 1 (editor)**. Alignator reads and writes `.mqxlz` files
(byte-identical round trip) and runs deterministic alignment checks. It
includes a **local alignment editor** with memoQ hotkeys, writes an HTML review
report and estimates the token cost of an AI ("deep") check. The AI review and
the re-aligner come next. See [docs/DESIGN.md](docs/DESIGN.md). The memoQ corpus file format is documented in [docs/MQXLZ_FORMAT.md](docs/MQXLZ_FORMAT.md); queued requests are in [docs/BACKLOG.md](docs/BACKLOG.md).

## Install

### Windows, step by step

1. Install Python 3.10 or newer from <https://www.python.org/downloads/>.
   In the installer, tick **"Add python.exe to PATH"**.
2. Get Alignator: on the GitHub page click **Code › Download ZIP** and unzip
   it, for example to `C:\Tools\alignator`. Or clone it with
   `git clone https://github.com/ztratilrec-design/alignator.git`.
3. Open **PowerShell** in that folder: in Explorer, choose File › Open
   Windows PowerShell, or right-click › Open in Terminal. Then run:

```bash
pip install -e .
```

4. Start the editor:

```bash
alignator edit
```

The editor opens in an Edge window. Use **File › Open** (Ctrl+Shift+O) to
pick a `.mqxlz` file. You can also pass the file directly:
`alignator edit "D:\Corpora\file.mqxlz"`. Keep the PowerShell window open
while you work; closing it (or pressing Ctrl+C in it) stops the editor.

To update later, download or `git pull` the new version. There is no need to
reinstall, because `-e` points Python at the folder.

### macOS / Linux

Alignator needs Python 3.10+ and no other packages:

```bash
pip install -e .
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
alignator edit corpus.mqxlz      # or just: alignator edit  (then File › Open)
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
| `Ctrl+L` | Synchro link of the active source and the active target segment, or confirm an auto link (source and target have separate cursors, as in memoQ) |
| `Ctrl+O` | Cross link of the active source and the active target segment |
| `Ctrl+R` | Remove the link |
| `Ctrl+M` | Mark as insertion |
| `Ctrl+Shift+C` | Confirm all auto links |
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | Bold / italic / underline (adds a tag pair) |
| `F9` | Copy the next missing source tag (or run of adjacent tags) into the target |
| `Alt+F9` | Insert all missing source tags into the target |
| `Ctrl+F8` | Remove all tags from the current cell |
| `Ctrl+Shift+Space` | Non-breaking space |
| `Enter` / `Esc` | Commit / discard a text edit |
| `Ctrl+Z` / `Ctrl+Y` | Undo / redo |
| `Ctrl+S`, `Ctrl+Shift+S`, `Ctrl+Shift+O` | Save, Save as, Open (also in the File menu) |
| `↑` / `↓` | In the first / last line of a cell: previous / next row |
| `Alt+↑` / `Alt+↓` | Previous / next row from anywhere |
| `Tab` / `Shift+Tab` | Other column, keeping each column's row / other column in the same row |
| `Shift+F3` | Change case of the selection (or the word at the cursor): lowercase → Title Case → UPPERCASE → lowercase |
| `F8` / `Shift+F8` | Next / previous issue |
| `Ctrl+Shift+N` | Add / edit the row comment |
| `Ctrl+Shift+P` | Document preview on/off |
| `Ctrl+Shift+F` | With text selected: filter for it right away; without a selection: go to the filter field |
| `Ctrl+G`, `F1` | Go to row, all hotkeys |

Two kinds of memoQ `.mqxlz` files are supported:

* **Alignment pairs** (LiveDocs alignments made from two files: HTML, Word,
  Excel …): every operation above.
* **Bilingual documents** (sent to LiveDocs from the translation editor, or
  imported bilingual CSV/TMX/Excel files, with `skeleton.xml`):
  text and tag editing, Ctrl+B/I/U written as memoQ formatting (`ctype`),
  `{1}` placeholders and Word tags (`rpr`, `bmk`, `tab`), and Ctrl+L to
  confirm the segment (memoQ status). Untranslated rows (empty target) are
  shown as "untranslated" rather than as alignment issues; you can type the
  translation into the empty cell, and the preview shows their source text
  in grey, as memoQ does. Ctrl+J joins a row with the next one, as
  memoQ does. Split and links are not available, because memoQ doesn't offer
  them in this file type either.

Formatting from Word and similar files (bold, italic, underline) is shown as
formatted text, as in memoQ. The **formatting tags** checkbox also shows it
as tags, for when you need to move or delete one.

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

Client documents used as samples go in `tests/fixtures/private/`. That folder
is ignored by git, so client content is never committed, and the tests that
need those files are skipped when they are absent (for example
`tests/test_bilingual.py`, which needs a memoQ bilingual document made from a
Word file).
