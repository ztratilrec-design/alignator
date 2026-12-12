# Alignator: design notes and roadmap

## Goal

Get bilingual alignments to 100% correct, and get there cheaply. Deterministic
methods do as much of the work as possible, AI is used where meaning has to be
understood, and the user always has the final say.

## Architecture

```
formats/  readers + writers  ──►  model.BiDoc  ◄──  every module works on this
                                     │
       check/  (deterministic)  ─────┤
       semantic/ (embeddings)   ─────┤   → flags, scores, proposed operations
       llm/    (deep check)     ─────┤
       align/  (re-aligner)     ─────┤
       rules/  (batch fixes)    ─────┘
                                     │
                cli  /  local web UI (editor)
```

* **One shared model.** `BiDoc` → `Pair` → `Side` → tokens. Tokens are text
  or a `Tag` (open, close, ph, ch). Tags are never flattened, so checks can
  compare them and writers can re-emit them exactly.
* **Faithful writers.** The `.mqxlz` writer copies unchanged units byte for
  byte and re-serializes changed units in memoQ's own style. This is verified:
  re-serializing *every* unit of the fixture gives a byte-identical file.
* **Edits are operations.** For example `merge_targets(709, 710)`,
  `move_text(739 → 740, at=char 112)`, `split`, `unlink` and `shift`. All
  checkers and the AI *propose* operations, and the user accepts or rejects
  them. Because they are operations, undo/redo, batch accept and a change log
  come naturally.
* **Zero required dependencies in the core.** Optional extras add embeddings,
  LLM clients and the UI.

## The detection ladder (cheap → expensive)

1. **Deterministic** (`check/`, done). Covers empty sides, numbers, tags,
   structure, length (a robust model learnt per file and widened for short
   strings), anchors (acronyms, codes, URLs) and shift hints. Shift hints come
   from hard tokens found in a neighbour, or from a complementary length
   imbalance between neighbours. Runs in linear time and handles hundreds of
   thousands of pairs in seconds.
2. **Semantic similarity** (planned, local, free). A multilingual sentence
   embedding model (LaBSE or similar, run through ONNX on the CPU) scores every
   pair. It also scores the alternatives: *s[i] vs t[i] + t[i+1]*, *s[i] vs a
   prefix or suffix of t[i]*, and so on. This catches the hard case where both
   segments have plausible lengths but a clause belongs to the neighbour: the
   similarity of the current pairing drops below that of a re-split. It also
   drives the re-aligner (point 4).
3. **LLM deep check** (planned, opt-in). It runs only on windows the cheaper
   layers flagged, or on the whole file if you ask. `alignator estimate` shows
   the expected tokens (and cost, with your prices) *before* anything is sent.
   The LLM gets a numbered window of rows and must return structured
   operations with a reason, never free text. Supported backends:
   * Claude API: a small model for routine windows, a larger one for
     escalations. Prompt caching covers the fixed instructions, and the batch
     API halves cost for non-urgent runs.
   * Any OpenAI-compatible local server (Ollama, LM Studio, llama.cpp) for
     fully local use.
   * "Off": layers 1–2 only.
4. **Re-aligner** (planned). For badly broken input, such as PDF extractions,
   Word files with stray line breaks, or whole regions shifted. Join both sides
   into continuous text, normalise it, re-segment it and re-align it.
   Normalising means de-hyphenating, rejoining lines broken by layout,
   removing page headers, footers and page numbers, and fixing spaces.
   Re-aligning uses dynamic programming over embedding similarity, allowing
   1:1, 1:2, 2:1, 0:1 and 1:0 links, as in Bertalign or Vecalign. High-scoring
   regions are kept as anchors, and only the gaps between anchors are
   re-aligned. Gaps that stay uncertain go to the LLM.

### Previews for aligned output (planned with the re-aligner)

* In the editor: the aligner knows where every segment sits in the source
  documents, so it can show both documents with the current segment
  highlighted and clickable. HTML directly, Word via HTML conversion, PDF
  as page images with the segment marked.
* In the .mqxlz for memoQ: memoQ keeps a preview only in bilingual documents
  (`skeleton.xml` = `<mq:externalparts><mq:preview>` with base64 ZIP: doc.html
  layout with `LABn` placeholders per paragraph label, prevDoc.html with
  `data-sIdx` segments, SegPartPreviewLocationContainer.xml). Alignator can
  generate this when saving aligned output as a bilingual document; to be
  confirmed with a memoQ import. Alignment pairs exported by memoQ have no
  skeleton.xml; whether memoQ would use one is untested.

## Product direction (draft, from user ideas, December 2026)

Few main parts, one interface, one shared document model:

| Part | Does |
|---|---|
| **Open / Edit** (the editor, the hub) | Any supported bilingual file; per-format metadata panel; preview where available; swap direction where meaningful |
| **Align** | Single file pairs or batches (folders, naming rules such as `_EN`/`_CZ`, `.en.`/`.cs.`) with a pairing preview before running; results open in the editor |
| **Check** | One engine with profiles: *Alignment* (deterministic → semantic → optional AI) and *Translation quality (MQM)*: MQM typology with severities, score per 1,000 words, pass/fail threshold, optional AI pass with token estimate; issues in the editor's issues column + report |
| **Convert** | File › Save as any format + batch conversion, with options: language codes, metadata mapping, formatting tags keep/convert/strip, swap direction |
| **Term Extractor** | Term candidates from bilingual/aligned material (local statistics + AI review); export CSV/TBX/memoQ termbase; feeds the terminology check |

Notes:

* Formats to add: memoQ translation bilinguals (memoQ XLIFF `.mqxliff`/
  `.mqxlz`, richer statuses, match rates, locked segments, comments; needs
  samples), memoQ two-column bilingual RTF/DOCX table, TMX, CSV/TSV, XLSX;
  possibly XLIFF 1.2/2.0, `.sdlxliff`. User to give the priority list.
* Metadata: TMX header attributes and per-unit `prop`s (add new), language
  codes short/long (`cs` ↔ `cs-CZ`); CSV/XLSX header row; mqxlz keywords,
  description, finished (done).
* Swap direction: TMX, CSV/XLSX easy; memoQ alignment pairs feasible (swap
  sides, metas, links), possibly unnecessary as LiveDocs is bidirectional;
  memoQ translation bilinguals: not offered (tied to the project direction).
* MQM: user to provide typology version, severity weights, scoring unit and
  threshold.

UI layout (mockups: `docs/mockups/`): a **module rail** on the left (Edit,
Align, Check, Convert, Terms, Settings) and **document tabs** at the top of
Edit (coloured by file kind). Edit has the grid + issues column, the preview
pane below, and a side panel with Assistant / Check / Comment. Align, Convert
and Terms are task screens: inputs, options, a job/results table, and
"open in editor" per result.

**Settings** (module rail, bottom):

* **AI models**: cloud providers (API keys stored in the OS credential
  store, e.g. Windows Credential Manager, never in plain config files or
  output) and local models (OpenAI-compatible endpoint URL, e.g. Ollama /
  LM Studio, model name); which model to use per task (assistant, alignment
  review, MQM, term extraction); "local only" switch; optional spending/
  token limits and the token estimate shown before every AI run.
* **Model list and prices, kept up to date** (the model landscape changes
  often):
  * *Availability*: each configured provider's models API, with the user's
    key (authoritative; also shows what the account can use). Anthropic
    `GET /v1/models` returns id, display name, date, context
    (`max_input_tokens`), output cap and capabilities, **but no prices**.
    OpenAI, Google (Gemini) and DeepSeek model lists also carry no prices
    (to re-check at implementation).
  * *Prices*: a maintained machine-readable catalog, e.g. LiteLLM's
    `model_prices_and_context_window.json` (open source, provider list
    prices incl. cache/batch) with OpenRouter's public `/api/v1/models`
    (per-token prices, which are OpenRouter's and usually equal the
    provider's) as a cross-check. Cached locally with source and date, a
    bundled offline fallback, and manual overrides (contract rates).
  * Refreshed at start when older than a day, plus a Refresh button; on
    failure the last known data is kept and marked. The Settings list can
    be filtered by provider (Anthropic, OpenAI, Google, DeepSeek; local =
    price 0) and shows context, $/1M in/out and a "new" marker. Token/cost
    estimates say "price unknown" rather than guess.
* **Metadata defaults** for output files and edits: User (currently the
  login name; it is written into memoQ's `mq:modifyingusername`), Client,
  Project, Domain, Subject, plus custom fields. They are applied per format
  where it has a place: TMX header/`prop`, memoQ keywords/description,
  CSV/XLSX columns. They can be overridden per job and edited per file.
  Possibly several named profiles (e.g. per client).

Additions (December 2026):

* **Five modules**: Edit, Align, Check, Convert, **Term Extractor** (lower
  priority). The **AI assistant** lives inside the editor and is not a
  separate module.
* **memoQ two-column bilingual RTF/DOCX: high priority.** Only target cells
  and comments change, everything else stays byte-identical (as for .mqxlz).
  Needs samples of each variant (RTF/DOCX, with/without comments and status).
* **Opening results**: a single alignment or a few open in the editor
  automatically. Large batches (tens to a few hundred HTML pairs) do not:
  they run as a job with a results list (per pair: status, row count, issues
  found), from which individual results can be opened. Configurable threshold.
* **MQM**: the user has their own ideas for the MQM logic and will provide
  them later.
* **Batch alignment output**: one file per pair, or combined. Combined into
  TMX/CSV/XLSX, each unit records its origin file (e.g. a TMX `prop`).
  Combined .mqxlz is possible but loses document boundaries; separate files
  are recommended for LiveDocs.
* **Formatting on conversion**: *keep* (in the target format's own tag
  form), *convert* (e.g. HTML `<b>` → memoQ native bold, bold → markers),
  *strip* (keep the text, keep spaces that tags stood in for). The same
  logic serves the editor's batch rules.
* **AI assistant in the grid**: a natural-language instruction plus a small
  sample of rows goes to the model. It returns a structured, inspectable edit
  operation (e.g. *convert tag pair `b` → ctype bold*; *rows fully bold:
  case → UPPER*), which runs locally on all rows, with a preview (count and
  before/after) and a single undoable Apply. It is cheap (only the instruction
  and a sample are sent), works with a local model, and can be saved as a
  batch-rule preset. Per-segment judgement tasks fall back to processing the
  rows with the model, with a token estimate first and the results as
  suggestions to accept or reject.
* **Term Extractor**: local candidate extraction (recurring n-grams,
  source/target co-occurrence in aligned rows), then an AI pass for
  filtering, lemmatising, pairing and short definitions. Output is a
  reviewable list with contexts, exported as CSV, TBX or a memoQ termbase
  import. It feeds the terminology check.

## Phases

| Phase | Content | Status |
|---|---|---|
| 0 | Model, `.mqxlz` reader/writer, deterministic checks, HTML report, token estimate | **done** |
| 1a | Alignment operations (split, join, synchro/cross link, unlink, insertion, confirm, text edit, formatting) written back to `.mqxlz` exactly as memoQ writes them; local editor with memoQ hotkeys, filters, metadata editing, issues column, first batch rules | **done** |
| 1b | Embeddings layer; LLM deep check returning proposals that can be accepted or rejected in the editor | next |
| 2 | More batch rule presets ("usual suspects": unwanted tags, …), accept/reject queue for proposals, editable keymap | |
| 3 | Re-aligner for broken or extracted text (PDF, DOCX) | |
| 4 | Converter: TMX, CSV, MD, XLIFF readers and writers, language and metadata options, keep or strip formatting | |
| 5 | Windows packaging (single exe or Tauri shell), settings, local-model setup | |

## How memoQ stores alignment edits (.mqxlz)

Learnt from the v2 fixture, which was edited by hand in memoQ 12.0:

| Edit | Stored as |
|---|---|
| Auto link | unit with both sides, `mq:type="Auto"`, aligner confidence |
| Synchro link (Ctrl+L) | unit with both sides, `mq:type="Confirmed"`, `mq:confidence="0"` |
| Unlinked segment | one-sided unit (other side `<source></source>`, no meta), `mq:type="Auto"`, confidence 0 |
| Insertion | one-sided unit, `mq:type="CrossLink"`, `mq:crosspair` = **its own** meta id |
| Cross link (Ctrl+O) | two one-sided units, `mq:type="CrossLink"`, each `mq:crosspair` = the other's meta id |
| Join (Ctrl+J) | joined text = first + first.endingws + second.startingws + second; new meta id; label range kept |
| Split (Ctrl+T) | both pieces get new meta ids; the cut position (characters, a tag counts as one) is appended to the first piece's `splitposlist`; whitespace at the cut goes to first.endingws / second.startingws |
| Unit order | linked pairs in order; between two pairs, all one-sided source units, then all one-sided target units |
| Any change | units renumbered 1..n; changed units get `mq:modifyingusername` and a new `mq:lastmodificationtime` |
| "Alignment is finished" | `mq:finished="true"` on `<file>` |
| memoQ nbsp | the character U+00A0 in the text; `<ph>&lt;mq:ch val="nbsp" /&gt;</ph>` is an nbsp *tag* that came from the HTML |

### Bilingual documents (`MQXliff-BiLingRefDoc`, e.g. from Word)

* One unit per segment pair. The `id` is a GUID (never renumbered), there is
  `mq:status` (Confirmed / NotConfirmed), and `mq:firstlabel`/`mq:lastlabel`
  sit on the unit. There is no per-side meta.
* Whitespace after a segment is a unit-level `<mq:endingws>`, which can itself
  contain tags. Alignator keeps it verbatim.
* Formatting: `<bpt id="1" ctype="bold|italic|underlined">{}</bpt>` …
  `<ept id="1">{}</ept>`. The pair shares the id, and there is no rid.
* Numbered inline tags (shown as `{1}` in memoQ): `<x id="2" />`.
* `skeleton.xml` (the original document) sits beside `document.mqxliff` in the
  ZIP and is written back unchanged.
* Word (.docx) files mix both tag styles in one segment: `ctype` formatting
  (paired by id) next to `<bpt rid>&lt;rpr id="1"&gt;</bpt>` / `bmk` tags
  (paired by rid). Pair keys are therefore kept separate (`i<id>` and `r<rid>`).
* Special characters are `<ph>&lt;mq:ch val="…" /&gt;</ph>`: a tab (shown as
  `tab`), an nbsp tag, and so on.
* Preview: `skeleton.xml` contains `<mq:preview>`, a base64 ZIP with
  `doc.html` (the layout, with `<span data-labIdx="n">LABn</span>` for every
  paragraph label) and `prevDoc.html` (memoQ's own rendering, segments
  marked `data-sIdx`). Alignator fills `doc.html` with the current segments
  of each `mq:firstlabel` (plus the unit-level start/end whitespace), after
  removing scripts, event handlers and external references. The frame is
  sandboxed.
* CSV, Excel (bilingual) and TMX imports produce the same bilingual format.
  Their preview is a table (`doc0.html` with a stylesheet, labels counted
  from 0). Longer files split it into `doc1.htmlp`, `doc2.htmlp` and so on,
  which Alignator joins. Word bullets use Symbol/Wingdings private-use code
  points (U+F0B7 …), which Alignator maps to Unicode (•, ▪, ➢ …).
* Excel *alignments* (two .xlsx files) are ordinary alignment pairs
  (`structpos` is the cell index). Their per-side whitespace can contain
  tags (`<mq:endingws><bpt ctype="bold">{}</bpt> <ept>…`), which is kept as
  XML.
* Escaping: segment text escapes only `& < >`, so quotes stay raw. Inside
  inline tags (`<bpt>&lt;a href=&quot;…`), quotes are escaped. The
  description is written without `xml:space`.
* Comments: a memoQ row comment is an XLIFF `<note>text</note>` right after
  `<target>` (one per row). Adding one stamps the unit with user and time.
  Alignator reads, adds, edits and deletes them (Ctrl+Shift+N) and keeps them
  through text and structural edits. Where memoQ puts the note in
  *alignment* files is not verified yet; Alignator uses the same place.
* Join (seen in a memoQ sample): the two units become one unit with a new
  GUID. Source and target are each joined with the whitespace stored between
  the units (first unit's endingws + second unit's startingws). The labels
  run from the first unit's firstlabel to the second's lastlabel, and the
  unit is stamped with user and time. skeleton.xml is not changed. Split is
  not offered by memoQ in this file type.

### Tag styles when Alignator creates or copies a tag

* HTML-style files: `<bpt id rid>`, with the pair linked by rid.
* ctype-style files: the pair shares the id.
* A tag copied from the source (F9 / Alt+F9) keeps its source id when that id
  is free in the target, as memoQ matches tags by id.

Earlier open item, now settled by the Word sample: memoQ's own markup for
bold/italic/underline is `ctype`. Ctrl+B/I/U write
`ctype` tags in files that use them (Word-based) and `<b>`/`<i>`/`<u>` in
HTML-based files.
