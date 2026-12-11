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
    for fn in (lambda: ed.split(4, "s", 3), lambda: ed.link(4, 5)):
        with pytest.raises(OpError):
            fn()
    ed.undo()
    assert d.pairs[n].attrs["mq:status"] == "NotConfirmed"


def test_few_flags_on_clean_document():
    d = mqxlz.read(FIX)
    assert sum(1 for r in check(d) if r.flags) <= 2


def test_join_like_memoq():
    """Synthetic: two units of one paragraph, the second starting with a space."""
    import re as _re
    u1 = ('<trans-unit id="c6e2d6d1-a541-42c0-a82b-7373c46afbd5" mq:modifyingusername="JD" '
          'mq:lastmodificationtime="2016-10-14T10:17:57.7378404Z" mq:firstlabel="62" mq:lastlabel="62" mq:status="NotConfirmed">\n'
          '<source>Věta jedna.</source>\n<target>Sentence one.</target>\n</trans-unit>')
    u2 = ('<trans-unit id="e7ad4d1a-49e3-403b-bd7b-e156e71cf5a4" mq:modifyingusername="JD" '
          'mq:lastmodificationtime="2016-10-14T10:17:57.7378404Z" mq:firstlabel="62" mq:lastlabel="62" mq:status="NotConfirmed">\n'
          '<source>Věta <bpt id="1" ctype="bold">{}</bpt>dvě<ept id="1">{}</ept></source>\n'
          '<target>Sentence <bpt id="1" ctype="bold">{}</bpt>two<ept id="1">{}</ept></target>\n'
          '<mq:startingws xml:space="preserve"> </mq:startingws>\n</trans-unit>')
    from alignator.model import BiDoc
    d = BiDoc("x", "cs", "en", [mqxlz.parse_unit(u1), mqxlz.parse_unit(u2)], container={"flavor": "bilingual"})
    ed = Editor(d, user="t")
    ed.join(0, "t")
    assert len(d.pairs) == 1
    out = mqxlz.serialize_unit(d.pairs[0], "\n", d.pairs[0].id, "ctype")
    assert '<source>Věta jedna. Věta <bpt id="1" ctype="bold">{}</bpt>dvě<ept id="1">{}</ept></source>' in out
    assert "<mq:startingws" not in out and d.pairs[0].id not in (mqxlz.parse_unit(u1).id, mqxlz.parse_unit(u2).id)
    assert _re.search(r'mq:firstlabel="62" mq:lastlabel="62" mq:status="NotConfirmed"', out)
    ed.undo()
    assert [p.raw for p in d.pairs] == [u1, u2]


def test_join_matches_memoq_sample():
    import re as _re
    before = Path(__file__).parent / "fixtures" / "private" / "docx_bilingual_comments.mqxlz"
    after = Path(__file__).parent / "fixtures" / "private" / "docx_bilingual_joined.mqxlz"
    if not (before.exists() and after.exists()):
        pytest.skip("private samples not present")
    d, v3 = mqxlz.read(before), mqxlz.read(after)
    k = next(i for i, (x, y) in enumerate(zip(d.pairs, v3.pairs)) if i and x.raw != y.raw)
    Editor(d, user="t").join(k, "s")
    strip = lambda u: _re.sub(r'id="[0-9a-f-]{36}"|mq:modifyingusername="[^"]*"|mq:lastmodificationtime="[^"]*"', "", u)
    assert strip(mqxlz.serialize_unit(d.pairs[k], "\r\n", d.pairs[k].id, "ctype")) == strip(v3.pairs[k].raw)
    assert len(d.pairs) == len(v3.pairs)


def test_untranslated_rows():
    """Bilingual rows with an empty target: kind 'untranslated', no alignment flags,
    editable, and written back as memoQ writes them (<target />)."""
    from alignator.check import check
    from alignator.model import BiDoc, link_kind
    u = ('<trans-unit id="2d758c38-87f6-46d1-9ed9-3df9d8bc51b2" mq:modifyingusername="X201" '
         'mq:lastmodificationtime="2026-12-11T21:37:50.3712732Z" mq:firstlabel="2" mq:lastlabel="2" mq:status="NotConfirmed">\n'
         '<source>Public commitment on European Statistics by the ESCB</source>\n<target />\n</trans-unit>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<xliff><file original="x" datatype="x-mmq-BiLingRefDoc" '
           'source-language="en" target-language="cs"><header></header><body>\n' + u + '\n</body></file></xliff>')
    d = mqxlz.loads(xml)
    p = d.pairs[0]
    assert link_kind(p) == "untranslated" and not any(r.flags for r in check(d))
    for q in d.pairs:
        q.dirty = True
    assert mqxlz.dumps(d) == xml
    Editor(d, user="t").edit(0, "t", ["Veřejný závazek ESCB"])
    assert "<target>Veřejný závazek ESCB</target>" in mqxlz.dumps(d) and link_kind(d.pairs[0]) == "auto"
