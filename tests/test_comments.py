"""Row comments: XLIFF <note>, as memoQ exports them (after <target>)."""
import zipfile
from pathlib import Path

import pytest

from alignator.formats import mqxlz
from alignator.ops import Editor

V1 = Path(__file__).parent / "fixtures" / "ecb_gc210625_en_cs.mqxlz"
PRIVATE = Path(__file__).parent / "fixtures" / "private" / "docx_bilingual_comments.mqxlz"

UNIT = ('<trans-unit id="15323e0a-3626-48df-a47b-cfcc7c0d4728" mq:modifyingusername="X201" '
        'mq:lastmodificationtime="2026-12-04T23:56:48.135635Z" mq:firstlabel="7" mq:lastlabel="7" mq:status="NotConfirmed">\n'
        '<source>Zdroj</source>\n<target>Target</target>\n<note>This is comment 2 on row 9.</note>\n'
        '<mq:startingws xml:space="preserve"> </mq:startingws>\n<mq:endingws xml:space="preserve"> </mq:endingws>\n</trans-unit>')


def test_note_parsed_and_written_in_place():
    p = mqxlz.parse_unit(UNIT)
    assert p.notes == ["This is comment 2 on row 9."] and len(p.extra) == 2
    assert mqxlz.serialize_unit(p, "\n") == UNIT


def test_set_change_delete_and_undo():
    d = mqxlz.read(V1)
    orig = mqxlz.to_bytes(d)
    ed = Editor(d, user="t")
    ed.set_comment(5, "Check the term & <b>")
    assert d.pairs[5].notes == ["Check the term & <b>"] and d.pairs[5].attrs["mq:modifyingusername"] == "t"
    assert "<note>Check the term &amp; &lt;b&gt;</note>" in mqxlz.dumps(d)
    ed.edit(5, "t", d.pairs[5].target.tokens + ["!"])          # comment survives a text edit
    assert d.pairs[5].notes
    ed.set_comment(5, "")
    assert not d.pairs[5].notes and "<note>" not in mqxlz.dumps(d)
    while ed.undo_stack:
        ed.undo()
    assert mqxlz.to_bytes(d) == orig


def test_comment_survives_structural_edits():
    d = mqxlz.read(V1)
    ed = Editor(d, user="t")
    ed.set_comment(738, "split me")
    ed.split(738, "t", 146)
    assert d.pairs[738].notes == ["split me"]
    ed.unlink(738, "s")
    assert any(p.notes == ["split me"] for p in d.pairs[736:742])


def test_private_sample():
    if not PRIVATE.exists():
        pytest.skip("private sample not present")
    d = mqxlz.read(PRIVATE)
    assert sum(1 for p in d.pairs if p.notes) == 2
    assert mqxlz.to_bytes(d) == zipfile.ZipFile(PRIVATE).read("document.mqxliff")
