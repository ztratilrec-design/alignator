# memoQ corpus files (.mqxlz): format reference

A practical specification of the `.mqxlz` files memoQ exports from LiveDocs
corpora. It was reverse-engineered from 12 real exports (memoQ 12.0.10) and
from edits made by hand in memoQ and compared before and after. It is
written to be self-contained: you can copy this file into another project and
work from it.

Status markers:

* **Verified**: observed in memoQ exports, and/or Alignator reproduces memoQ's
  output exactly (byte-identical, or identical apart from new GUIDs, user
  names and timestamps).
* **Unverified**: an assumption not yet confirmed against memoQ.

Reference implementation: `src/alignator/formats/mqxlz.py` (reader/writer)
and `src/alignator/ops.py` (structural edits) in this repository.

---

## 1. Container

* A ZIP archive. **Verified** entries:
  * `document.mqxliff`: always present.
  * `skeleton.xml`: present only in *bilingual documents* (§3.2); holds only
    a document preview (§9).
* memoQ's own ZIPs use deflate, the UTF-8 file-name flag (bit 11) and ZIP64
  headers (version needed 4.5). Python's `zipfile` reads them. Alignator
  writes a plain deflate ZIP without ZIP64. **Unverified** whether memoQ cares
  (an import test is pending).
* Keep any other entries and write them back unchanged.

## 2. document.mqxliff: encoding and layout

* UTF-8 **with BOM**, CRLF line endings. **Verified.**
* XLIFF 1.2 with a memoQ namespace. The `mq:` prefix is bound to a URI that
  depends on the file kind:
  * `xmlns:mq="MQXliff-AlignmentRefDoc"` for alignment pairs
  * `xmlns:mq="MQXliff-BiLingRefDoc"` for bilingual documents
* Layout: one element per line, roughly. Element content is **not**
  pretty-printed: `<source>…</source>` holds exactly the segment text.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<xliff version="1.2" xmlns="urn:oasis:names:tc:xliff:document:1.2" xmlns:mq="MQXliff-AlignmentRefDoc" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="urn:oasis:names:tc:xliff:document:1.2 xliff-core-1.2-transitional.xsd">
<file original="ecb.en.html-ecb.cs.html" datatype="x-mmq-AlignmentRefDoc" source-language="en" target-language="cs" mq:finished="false"><header>
<tool tool-id="MQ" tool-name="MemoQ" tool-version="12.0.10" tool-company="Kilgray" />
<mq:keywords>
<mq:keyword xml:space="preserve">ecb</mq:keyword>
<mq:keyword xml:space="preserve">2021</mq:keyword></mq:keywords>
<mq:description />
</header><body>
<trans-unit …>…</trans-unit>
…
</body>
</file>
</xliff>
```

### 2.1 Header

| Item | Where | Notes |
|---|---|---|
| Document name | `<file original="…">` | Usually `source-file-target-file` for alignment pairs, or the file name (with an extra repeated extension, e.g. `x.docx.docx`) for bilingual documents. |
| Languages | `source-language`, `target-language` | memoQ codes: `en`, `cs`, `de` … |
| Kind | `datatype` | `x-mmq-AlignmentRefDoc` or `x-mmq-BiLingRefDoc` |
| "Alignment is finished" | `mq:finished="true|false"` on `<file>` | Alignment pairs only. **Verified.** |
| Keywords | `<mq:keywords>` with one `<mq:keyword xml:space="preserve">` per keyword | Empty: memoQ writes either `<mq:keywords />` or `<mq:keywords></mq:keywords>`. Keep the form the file uses. |
| Description | `<mq:description>text</mq:description>`, empty `<mq:description />` | **No** `xml:space` attribute. **Verified.** |
| Tag definitions | `<mq:tagdefinition …>` | Bilingual documents only (describes the import filter's tags). Keep it verbatim. |
| Skeleton reference | `<skl><external-file href="skeleton.xml" /></skl>` | Bilingual documents only. |

When memoQ **imports** a .mqxlz into LiveDocs, the corpus document is named
after the **file name**. memoQ removes `.mqxlz` *and* the last remaining
"extension": `X.html_ALIGN.mqxlz` became `X`. **Observed once; to be confirmed.**

## 3. Two kinds of corpus file

### 3.1 Alignment pair (`x-mmq-AlignmentRefDoc`)

Made in LiveDocs by aligning two files (HTML, Word, Excel …). An alignment
is really **two independent segment sequences plus links between them**. The
file flattens this into a list of `<trans-unit>`s. Supports split, join,
synchro links, cross links and insertions.

### 3.2 Bilingual document (`x-mmq-BiLingRefDoc`)

Sent to LiveDocs from the translation editor, or imported from bilingual
CSV/TMX/Excel. It has one unit per segment pair, a GUID id and a translation
status. It has a `skeleton.xml` with a preview. memoQ offers **join** but not
split or links here.

## 4. Trans-units in alignment pairs

### 4.1 Unit attributes (in this order)

```xml
<trans-unit id="709" mq:modifyingusername="USER" mq:lastmodificationtime="2026-12-04T22:36:01.2389758Z" mq:confidence="0" mq:crosspair="…" mq:splitjoinbyuser="false" mq:type="Confirmed">
```

| Attribute | Meaning |
|---|---|
| `id` | **1..n in document order.** memoQ renumbers all units after structural edits. **Verified.** |
| `mq:modifyingusername` | Only on units changed by a person (memoQ user name). |
| `mq:lastmodificationtime` | UTC, **7 fractional digits**, `Z`. |
| `mq:confidence` | Aligner score 0..1. `"0"` for links made by a person. |
| `mq:crosspair` | Only on cross-linked or insertion units (§4.4). |
| `mq:splitjoinbyuser` | Always `"false"` in all samples, even after user splits and joins. |
| `mq:type` | `Auto` (aligner), `Confirmed` (synchro link by a person) or `CrossLink` (cross link and insertion). |

### 4.2 Unit content

```xml
<trans-unit id="2" …>
<source>The European Central Bank (ECB) is …</source>
<target>Evropská centrální banka (ECB) je …</target>
<mq:sourcemeta mq:id="eead1442-df7c-4623-87cd-82ccf0ef507c" mq:firstlabel="2" mq:lastlabel="2" mq:structpos="html / head#1"><mq:startingws xml:space="preserve" />
<mq:endingws xml:space="preserve"> </mq:endingws>
<mq:splitposlist /></mq:sourcemeta>
<mq:targetmeta mq:id="68085be8-…" mq:firstlabel="2" mq:lastlabel="2" mq:structpos="html / head#1"><mq:startingws xml:space="preserve" />
<mq:endingws xml:space="preserve"> </mq:endingws>
<mq:splitposlist /></mq:targetmeta>
</trans-unit>
```

Per side (`sourcemeta` / `targetmeta`):

| Item | Meaning |
|---|---|
| `mq:id` | GUID of this *segment* (not of the unit). Cross links refer to it. |
| `mq:firstlabel`, `mq:lastlabel` | Paragraph/label range of the original document (several segments can share a label). Excel: the cell index. |
| `mq:structpos` | Position in the document structure (`html / body#1 / div#4 / p#11`, Word: `trans-units / trans-unit#16 / struct-rpr#1`, Excel: the cell number). |
| `mq:startingws`, `mq:endingws` | Whitespace before and after the segment, **outside** the segment text. Can contain inline tags, e.g. a bold space: `<mq:endingws xml:space="preserve"><bpt id="1" ctype="bold">{}</bpt> <ept id="1">{}</ept></mq:endingws>`. Empty is written as `<mq:startingws xml:space="preserve" />`. |
| `mq:splitposlist` | `<mq:splitposlist />` or `<mq:splitposlist><mq:sp pos="146" /></mq:splitposlist>`: cut positions of splits (§6.2). |

### 4.3 Link kinds

| Kind | How it is stored |
|---|---|
| Auto link | Unit with both sides, `mq:type="Auto"`, aligner confidence. |
| Synchro link (Ctrl+L) | Unit with both sides, `mq:type="Confirmed"`, `mq:confidence="0"`. |
| Unlinked segment | One-sided unit: the missing side is an empty element `<source></source>` **and its meta block is absent**. `mq:type="Auto"`, `mq:confidence="0"`. |
| Insertion | One-sided unit, `mq:type="CrossLink"`, `mq:crosspair` = **its own** side's `mq:id`. |
| Cross link (Ctrl+O) | **Two** one-sided units (one source-only, one target-only), both `mq:type="CrossLink"`, each `mq:crosspair` = the *other* unit's segment `mq:id`. |

### 4.4 Unit order

Linked pairs appear in document order. **Between two pairs, all one-sided
source units come first, then all one-sided target units.** This applies to
unlinked, cross-linked and insertion units alike. **Verified.** A synchro link
must not cross another synchro link; crossing links must be cross links.

## 5. Trans-units in bilingual documents

```xml
<trans-unit id="f9d68214-e120-4efc-aa4a-c038c939af57" mq:modifyingusername="USER" mq:lastmodificationtime="2016-10-14T10:17:57.7378404Z" mq:firstlabel="2" mq:lastlabel="2" mq:status="NotConfirmed">
<source>…</source>
<target>…</target>
<note>This is comment 1 on row 2</note>
<mq:startingws xml:space="preserve"> </mq:startingws>
<mq:endingws xml:space="preserve"> </mq:endingws>
</trans-unit>
```

* `id` is a **GUID** and is never renumbered.
* `mq:status`: `Confirmed`, `NotConfirmed` (others likely, unobserved).
* Labels sit on the unit (`mq:firstlabel`/`mq:lastlabel`). There are no
  per-side meta blocks.
* Whitespace is unit-level, `<mq:startingws>`/`<mq:endingws>`, only when
  non-empty. It may contain inline tags.
* Untranslated segment: `<target />` (self-closing). **Verified.**
* Attribute order: `id, mq:modifyingusername, mq:lastmodificationtime, mq:firstlabel, mq:lastlabel, mq:status`.

## 6. Structural edits (as memoQ writes them)

### 6.1 Join, alignment pair (Ctrl+J) **Verified**

* Joined text = first segment + first.`endingws` + second.`startingws` +
  second segment (whitespace goes *into* the text).
* The joined segment gets a **new `mq:id`**. `firstlabel` comes from the
  first segment and `lastlabel` from the second. `startingws` comes from the
  first and `endingws` from the second. `splitposlist` is empty.
* The unit keeps or gets its link. After a user link: `mq:type="Confirmed"`,
  `confidence="0"`.

### 6.2 Split, alignment pair (Ctrl+T) **Verified**

* Both pieces get **new `mq:id`s**. Labels and `structpos` are copied to both.
* The cut position is appended to the **first** piece's `splitposlist`
  (`<mq:sp pos="146" />`). It is the character offset in the segment, where
  **each inline tag counts as one character**.
* Whitespace at the cut moves out of the text: trailing whitespace of piece 1
  goes to its `endingws`, leading whitespace of piece 2 goes to its
  `startingws`. Piece 2 inherits the original `endingws`, and piece 1 the
  original `startingws`.
* Piece 1 keeps the link (and the unit's attributes). Piece 2 becomes an
  unlinked one-sided unit.

### 6.3 Join, bilingual document **Verified**

* The two units become **one unit with a new GUID**. Source and target are
  each joined with the stored whitespace (first unit's `endingws` + second
  unit's `startingws`, e.g. a space).
* The joined unit's outer `startingws` comes from the first unit and its
  `endingws` from the second. Labels run from first to last. The unit is
  stamped with user and time.
* `skeleton.xml` is **not** changed.
* memoQ does not offer split here.

### 6.4 Any change

* Changed units get `mq:modifyingusername` + a new `mq:lastmodificationtime`.
  Untouched units stay byte-identical. Alignment pairs are renumbered 1..n.
* A text edit keeps `mq:type` and `mq:confidence` (memoQ only stamped the
  user and time).

## 7. Inline tags

### 7.1 Two styles, which can appear in the same segment

**HTML/XML-based documents**: the original markup, escaped, in `bpt`/`ept`/`ph`. Pairs are linked by **`rid`**:

```xml
<bpt id="1" rid="1">&lt;a href=&quot;/paym/target/tips/html/index.en.html&quot;&gt;</bpt>TIPS<ept id="2" rid="1">&lt;/a&gt;</ept>
```

In the target, the same tags usually keep the source **id** but get their own
**rid** (e.g. `rid="2"`).

**Word/Excel formatting (memoQ native bold/italic/underline)**: `ctype` with
placeholder content `{}`. Pairs share the same **id**; there is no rid, and
only `bpt` carries `ctype`:

```xml
<bpt id="1" ctype="bold">{}</bpt>ACME s. r. o.<ept id="1">{}</ept>
<bpt id="2" ctype="italic">{}</bpt>…<ept id="2">{}</ept>
<bpt id="3" ctype="underlined">{}</bpt>…<ept id="3">{}</ept>
```

memoQ shows these as formatted text, not as tags. Pairs may overlap or close
in either order. `superscript`/`subscript` are probably analogous
(**unverified**).

Word files mix both styles in one segment (`ctype` formatting next to
`rid`-paired `rpr`/`bmk` tags):

```xml
<bpt id="1" ctype="bold">{}</bpt><ph id="2">&lt;/rpr id=&quot;0&quot; transform=&quot;close&quot;&gt;</ph><bpt id="3" rid="1">&lt;rpr id=&quot;1&quot;&gt;</bpt>1.<bpt id="4" ctype="underlined">{}</bpt><ph id="5">&lt;mq:ch val=&quot;	&quot; /&gt;</ph>Heading<ept id="1">{}</ept><ept id="4">{}</ept><ept id="6" rid="1">&lt;/rpr id=&quot;1&quot; transform=&quot;close&quot;&gt;</ept>
```

→ When pairing tags, keep **id-keys and rid-keys apart** (`bpt id=1` +
`ept id=1` is one pair, `bpt id=3 rid=1` + `ept id=6 rid=1` another).

### 7.2 Other tags

| Tag | Meaning |
|---|---|
| `<x id="2" />` | Numbered placeholder, shown in memoQ as `{1}`, `{2}` … (numbered by order in the segment, not by id). |
| `<ph id="5">&lt;mq:ch val=&quot;	&quot; /&gt;</ph>` | Special character as a tag: here a **tab** (memoQ shows `tab`). |
| `<ph id="1">&lt;mq:ch val=&quot;nbsp&quot; /&gt;</ph>` | Non-breaking space **as a tag** (from HTML `&nbsp;`). |
| `<ph>&lt;rpr id=&quot;0&quot;&gt;</ph>` / `<ph>&lt;/rpr … transform=&quot;close&quot;&gt;</ph>` | Word run-property tags. memoQ draws a `ph` as an opening or closing arrow according to its content. |
| `<it pos="open|close">` | Isolated tag (XLIFF). Not seen yet. |

### 7.3 Non-breaking space

* **memoQ's own nbsp** (Ctrl+Shift+Space) is the character **U+00A0** in the
  text.
* `<ph>&lt;mq:ch val="nbsp" /&gt;</ph>` is an nbsp **tag** carried over from
  HTML `&nbsp;`. Both can occur.

### 7.4 Creating new tags

* Use ids that are free in the segment. A tag copied from the source keeps
  the source id when it is free (memoQ matches source and target tags by id).
* HTML style: `<bpt id="n" rid="r">…</bpt>` … `<ept id="m" rid="r">…</ept>`.
* ctype style: `<bpt id="n" ctype="bold">{}</bpt>` … `<ept id="n">{}</ept>`.

## 8. Escaping and whitespace rules **Verified**

* Segment text escapes **only** `&`, `<`, `>`. Quotes (`"`) and apostrophes
  stay **raw**.
* Text **inside** inline tags additionally escapes `"` as `&quot;`
  (`&lt;a href=&quot;…&quot;&gt;`).
* Attribute values: `&`, `<`, `>`, `"` escaped.
* Empty elements are written with a space before the slash: `<mq:splitposlist />`,
  `<x id="2" />`, `<target />`.
* Empty segment side: alignment pairs `<source></source>`; bilingual
  untranslated `<target />`.

## 9. Comments **Verified (bilingual documents)**

* A memoQ row comment is an XLIFF `<note>text</note>`, placed **right after
  `</target>`** (before any unit-level whitespace elements). There is one per
  row in all samples.
* Adding or changing a comment stamps the unit with user and time.
* LiveDocs comment icons without text are **not** exported.
* Placement in alignment pairs: **unverified** (assumed the same).

## 10. skeleton.xml and the document preview

```xml
<?xml version="1.0" encoding="UTF-8"?>
<mq:externalparts xmlns:mq="MQXliff-ExternalParts">
  <mq:preview>BASE64…</mq:preview>
</mq:externalparts>
```

`skeleton.xml` contains **only** the preview, a base64-encoded ZIP. Present
only in bilingual documents.

| Entry in the preview ZIP | Content |
|---|---|
| `doc.html` (Word) or `doc0.html` (+ `doc1.htmlp`, `doc2.htmlp` … for longer CSV/TMX) | The layout. Every paragraph label is a placeholder `<span data-labIdx="7">LAB7</span>` (CSV adds an extra attribute). Labels start at 1 (Word) or 0 (CSV/TMX). |
| `docN.htmlp` | The same page without `<base>`. |
| `prevDoc.html` | memoQ's rendering of the translation. Each segment is `<span data-sIdx="k">` (k = unit index, 0-based). |
| `SegPartPreviewLocationContainer.xml` | Which doc part (`doc0`, `doc1` …) each label is in. |
| `ITagPreviewInfo.*`, `docN.repl` | Auxiliary (may be empty). |
| `muliPreview.css` / `TMXPreview.css` | Stylesheet for CSV/Excel or TMX table previews. |

* A live preview = `doc.html` with every `LABn` replaced by the current
  segments whose unit `mq:firstlabel == n` (plus unit-level whitespace).
* Word bullets use Symbol/Wingdings private-use code points (U+F0B7 •,
  U+F0A7 ▪, U+F0D8 ➢ …), which browsers cannot show without mapping.
* The HTML contains `<base href="file:///…">` pointing at memoQ's local
  folder. Strip it, and anything that loads external resources, before
  showing it.
* memoQ does not rewrite `skeleton.xml` when segments are joined.
* Alignment pairs have **no** `skeleton.xml`. Whether memoQ would use one is
  untested.

## 11. Pitfalls

1. **Do not re-serialize with an XML library** if you need memoQ-identical
   output: quoting, empty-element style and line endings change. Splice raw
   text instead: keep each unchanged `<trans-unit>` byte for byte and write
   only changed ones.
2. Keep unknown unit-level elements verbatim (the bilingual unit-level
   whitespace, notes, anything new).
3. Handle CRLF, the BOM, and segments that contain line breaks inside
   `<note>`.
4. Large files: 250,000 units parse in about 20 s with regex splitting in
   Python. An XML tree is slower and loses formatting.
5. Identical source/target segments (names, numbers, URLs) are common. Leave
   them out of any statistics, such as length ratios.

## 12. Open questions

* Whether memoQ re-imports files written by a third party without
  complaint, including its ZIP64 preference (import test pending).
* Comment placement in alignment pairs.
* `superscript`/`subscript` ctype names, other `mq:status` values, `<it>` tags.
* How memoQ names a document imported from a .mqxlz (§2.1).
