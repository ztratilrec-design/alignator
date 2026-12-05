"""Replays the edits made by hand in memoQ (v1 -> v2 fixture) with the
Editor and checks that the result has the same structure as memoQ's file."""
from pathlib import Path

import pytest

from alignator.formats import mqxlz
from alignator.model import link_kind
from alignator.ops import Editor, OpError

FIX = Path(__file__).parent / "fixtures"
V1 = FIX / "ecb_gc210625_en_cs.mqxlz"
V2 = FIX / "ecb_gc210625_en_cs_v2_memoq_edited.mqxlz"


def normalized(doc):
    """Structure without ids, timestamps and user names."""
    pos = {}
    for i, p in enumerate(doc.pairs):
        for side in (p.source, p.target):
            if side.meta.get("id"):
                pos[side.meta["id"]] = i
    out = []
    for i, p in enumerate(doc.pairs):
        row = [link_kind(p), p.attrs.get("mq:confidence")]
        cp = p.attrs.get("mq:crosspair")
        row.append(pos.get(cp) - i if cp else None)
        for side in (p.source, p.target):
            m = {k: v for k, v in side.meta.items() if k != "id"}
            row.append((side.plain(), sorted(m.items(), key=str)))
        out.append(row)
    return out


def replay(doc):
    ed = Editor(doc, user="test")
    # 709 + 710: join the Czech segments, then Ctrl+L
    ed.join(708, "t")
    ed.link(708, 708)
    ed.nbsp_to_char([708])
    # 718 (v1 719): remove link, mark source as insertion
    ed.unlink(717, "s")
    ed.insertion(717, "s")
    # 739/740: split Czech 739 and English 740, fix the full stop, cross-link
    ed.split(738, "t", 146)
    tgt = doc.pairs[738].target
    ed.edit(738, "t", tgt.tokens[:-1] + [tgt.tokens[-1] + "."])
    ed.split(740, "s", 134)
    # now: 738 pair, 739 Czech "Účelem…" alone, 740 pair (The aim… / Související…), 741 "The related…" alone
    ed.link(740, 739, kind="cross")
    row = lambda which, text: next(i for i, p in enumerate(doc.pairs)
                                   if (p.source if which == "s" else p.target).plain().startswith(text))
    ed.link(row("s", "The related documentation"), row("t", "Související podklady"), kind="cross")
    ed.set_header(finished=True)
    return ed


def test_replay_matches_memoq():
    doc = mqxlz.read(V1)
    replay(doc)
    expected = mqxlz.read(V2)
    got, exp = normalized(doc), normalized(expected)
    assert len(got) == len(exp)
    diffs = [(i, g, e) for i, (g, e) in enumerate(zip(got, exp)) if g != e]
    assert not diffs, diffs[:3]
    assert doc.finished


def test_written_file_reads_back(tmp_path):
    doc = mqxlz.read(V1)
    replay(doc)
    out = tmp_path / "x.mqxlz"
    mqxlz.write(doc, out)
    again = mqxlz.read(out)
    assert normalized(again) == normalized(mqxlz.read(V2))
    assert [p.id for p in again.pairs] == [str(i) for i in range(1, len(again.pairs) + 1)]
    # untouched units are written byte for byte (apart from renumbering)
    assert again.pairs[0].raw == mqxlz.read(V2).pairs[0].raw


def test_undo_redo_restores_exactly():
    doc = mqxlz.read(V1)
    original = mqxlz.to_bytes(doc)
    ed = replay(doc)
    after = mqxlz.to_bytes(doc)
    while ed.undo_stack:
        ed.undo()
    assert mqxlz.to_bytes(doc) == original
    while ed.redo_stack:
        ed.redo()
    assert normalized(doc) == normalized(mqxlz.read(V2))
    assert len(mqxlz.to_bytes(doc)) == len(after)


def test_crossing_synchro_link_refused():
    doc = mqxlz.read(V1)
    ed = Editor(doc)
    ed.unlink(10, "s")
    with pytest.raises(OpError):
        ed.link(10, 13)   # would cross the links of rows 12-13


def test_split_join_roundtrip():
    doc = mqxlz.read(V1)
    before = doc.pairs[738].target.plain()
    ed = Editor(doc)
    ed.split(738, "t", 146)
    ed.join(738, "t")
    assert doc.pairs[738].target.plain() == before


def test_copy_source_tags_html_style():
    from alignator.server import _from_client
    doc = mqxlz.read(V1)
    ed = Editor(doc, user="t")
    i = next(k for k, p in enumerate(doc.pairs) if p.source.plain() == "Developments in cross-currency settlement in TIPS")
    src, tgt = doc.pairs[i].source.tokens, doc.pairs[i].target.tokens
    ed.edit(i, "t", _from_client([{"src": 0}, "Vývoj v TIPS", {"src": 2}], tgt, src, "html"))
    xml = mqxlz.serialize_inline(doc.pairs[i].target.tokens, "html")
    assert xml == '<bpt id="1" rid="1">&lt;em&gt;</bpt>Vývoj v TIPS<ept id="2" rid="1">&lt;/em&gt;</ept>'


def test_join_half_rows_from_empty_cell():
    doc = mqxlz.read(V1)
    ed = Editor(doc, user="t")
    src, tgt = doc.pairs[717].source.plain(), doc.pairs[717].target.plain()
    ed.insertion(717, "s")                       # pair -> source-only row 717 + target-only row 718
    assert not doc.pairs[717].target.present and not doc.pairs[718].source.present
    ed.join(717, "t")                            # cursor in the empty target cell of row 717
    p = doc.pairs[717]
    assert (p.source.plain(), p.target.plain()) == (src, tgt) and link_kind(p) == "confirmed"
    ed.undo(); ed.undo()
    ed.insertion(717, "s")
    ed.join(718, "s")                            # or in the empty source cell of row 718
    assert doc.pairs[717].target.plain() == tgt
    with pytest.raises(OpError):
        ed.join(708, "s")                        # row 709 (source empty) next to a full pair: nothing to join


def test_join_half_rows_from_the_segment_side():
    doc = mqxlz.read(V1)
    ed = Editor(doc, user="t")
    src, tgt = doc.pairs[717].source.plain(), doc.pairs[717].target.plain()
    nxt = doc.pairs[718].source.plain()
    ed.insertion(717, "s")                       # source-only row 718, target-only row 719 (1-based)
    ed.join(717, "s")                            # cursor on the source text: joins with the half row below
    assert (doc.pairs[717].source.plain(), doc.pairs[717].target.plain()) == (src, tgt)
    assert doc.pairs[718].source.plain() == nxt   # the next row was not touched
