"""memoQ bilingual documents (LiveDocs, from Word): ctype formatting, <x/>
placeholders, unit-level whitespace, GUID ids, status, skeleton.xml."""
import zipfile
from pathlib import Path

import pytest

from alignator.check import check
from alignator.formats import mqxlz
from alignator.model import Tag
from alignator.ops import Editor, OpError
from alignator.server import _from_client

# A real client document: kept out of git (tests/fixtures/private/ is ignored).
FIX = Path(__file__).parent / "fixtures" / "private" / "word_bilingual_cs_en.mqxlz"
pytestmark = pytest.mark.skipif(not FIX.exists(), reason="private sample not present")


def unit_with(doc, kinds):
    """Index of the first unit whose source tags are exactly `kinds`."""
    return next(i for i, p in enumerate(doc.pairs)
                if [(t.kind, t.name) for t in p.source.tokens if isinstance(t, Tag)] == kinds
                and [(t.kind, t.name) for t in p.target.tokens if isinstance(t, Tag)] == kinds)


def test_roundtrip_and_flavor():
    d = mqxlz.read(FIX)
    assert d.container["flavor"] == "bilingual" and d.container["style"] == "ctype"
    assert (d.source_lang, d.target_lang) == ("cs", "en")
    orig = zipfile.ZipFile(FIX).read("document.mqxliff")
    assert mqxlz.to_bytes(d) == orig
    for p in d.pairs:
        p.dirty = True
    assert mqxlz.to_bytes(d) == orig   # incl. unit-level <mq:endingws> with tags


def test_tags_parsed():
    d = mqxlz.read(FIX)
    unit_with(d, [("open", "i"), ("ph", "x"), ("close", "i")])
    unit_with(d, [("open", "u"), ("close", "u")])
    assert any(p.extra and "endingws" in p.extra[0] for p in d.pairs)


def test_skeleton_kept(tmp_path):
    d = mqxlz.read(FIX)
    out = tmp_path / "x.mqxlz"
    mqxlz.write(d, out)
    a, b = zipfile.ZipFile(out), zipfile.ZipFile(FIX)
    assert a.namelist() == b.namelist() and a.read("skeleton.xml") == b.read("skeleton.xml")


def test_bold_and_copied_tags_in_memoq_style():
    d = mqxlz.read(FIX)
    ed = Editor(d, user="t")
    i = unit_with(d, [("open", "i"), ("ph", "x"), ("close", "i")])
    src, tgt = d.pairs[i].source.tokens, d.pairs[i].target.tokens
    k = [n for n, t in enumerate(src) if isinstance(t, Tag)]
    text = d.pairs[i].target.plain()
    # target with all tags removed, then F9-style copies of the source tags
    ed.edit(i, "t", _from_client([{"src": k[0]}, "A", {"src": k[1]}, text, {"src": k[2]}], tgt, src, "ctype"))
    out = mqxlz.serialize_inline(d.pairs[i].target.tokens, "ctype")
    ids = {t.attrs["id"] for t in src if isinstance(t, Tag)}
    assert out.startswith('<bpt id="') and 'ctype="italic">{}</bpt>A<x id="' in out
    assert out.endswith("{}</ept>") and all(f'id="{x}"' in out for x in ids)
    j = next(n for n, p in enumerate(d.pairs) if not p.target.tags and len(p.target.plain()) > 10)
    t = d.pairs[j].target.plain()
    ed.edit(j, "t", _from_client([t[:3], {"new": "open", "name": "b"}, t[3:], {"new": "close", "name": "b"}],
                                 d.pairs[j].target.tokens, None, "ctype"))
    assert mqxlz.serialize_inline(d.pairs[j].target.tokens, "ctype").endswith(
        '<bpt id="1" ctype="bold">{}</bpt>' + mqxlz.escape_text(t[3:]) + '<ept id="1">{}</ept>')


def test_status_confirm_and_structural_refusal():
    d = mqxlz.read(FIX)
    ed = Editor(d, user="t")
    n = next(k for k, p in enumerate(d.pairs) if p.attrs.get("mq:status") == "NotConfirmed")
    ed.link(n, n)
    assert d.pairs[n].attrs["mq:status"] == "Confirmed" and d.pairs[n].id.count("-") == 4
    for fn in (lambda: ed.split(4, "s", 3), lambda: ed.join(4, "s"), lambda: ed.link(4, 5)):
        with pytest.raises(OpError):
            fn()
    ed.undo()
    assert d.pairs[n].attrs["mq:status"] == "NotConfirmed"


def test_few_flags_on_clean_document():
    d = mqxlz.read(FIX)
    assert sum(1 for r in check(d) if r.flags) <= 2
