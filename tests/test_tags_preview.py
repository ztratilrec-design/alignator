"""Mixed tag styles in one segment, memoQ special characters, preview, comments.
Synthetic XML (no client content); the preview test uses a private sample if present."""
from pathlib import Path

import pytest

from alignator import preview
from alignator.formats import mqxlz
from alignator.model import Tag

# a Word (.docx) segment: ctype formatting and rid-paired <rpr> in one segment, a tab character
UNIT = ('<trans-unit id="73a295fd-37c1-4f58-a60d-1321d1b3a2ef" mq:firstlabel="4" mq:lastlabel="4" mq:status="NotConfirmed">\n'
        '<source><bpt id="1" ctype="bold">{}</bpt><bpt id="3" rid="1">&lt;rpr id=&quot;1&quot;&gt;</bpt>1.'
        '<bpt id="4" ctype="underlined">{}</bpt><ph id="5">&lt;mq:ch val=&quot;\t&quot; /&gt;</ph>Heading'
        '<ept id="1">{}</ept><ept id="4">{}</ept><ept id="6" rid="1">&lt;/rpr id=&quot;1&quot; transform=&quot;close&quot;&gt;</ept></source>\n'
        '<target>Nadpis</target>\n'
        '<mq:comments><mq:comment creatorname="AB">Check the term</mq:comment></mq:comments>\n'
        '</trans-unit>')


def test_mixed_pairing_and_tab():
    p = mqxlz.parse_unit(UNIT)
    tags = [(t.kind, t.name) for t in p.source.tokens if isinstance(t, Tag)]
    assert tags == [("open", "b"), ("open", "rpr"), ("open", "u"), ("ch", "tab"),
                    ("close", "b"), ("close", "u"), ("close", "rpr")]
    assert mqxlz.serialize_unit(p, "\n") == UNIT


def test_copied_tab_keeps_its_character():
    tab = next(t for t in mqxlz.parse_unit(UNIT).source.tokens if isinstance(t, Tag) and t.kind == "ch")
    copy = Tag(kind="ch", name=tab.name, attrs={"val": tab.attrs["val"]})
    assert mqxlz.serialize_inline(["a", copy, "b"], "ctype") == 'a<ph id="1">&lt;mq:ch val=&quot;\t&quot; /&gt;</ph>b'


def test_comments_read():
    p = mqxlz.parse_unit(UNIT)
    assert preview.comments(p) == [{"text": "Check the term", "who": "AB"}]


def test_sanitize():
    h = preview.sanitize('<base href="file:///P:/x/"><script>x()</script><p onclick="x()">a</p>'
                         '<img src="file:///C:/a.png"><img src="data:image/png;base64,AA">')
    assert "<script" not in h and "onclick" not in h and "file:" not in h and "data:image/png" in h


PRIVATE = Path(__file__).parent / "fixtures" / "private"


@pytest.mark.parametrize("name", ["docx_bilingual_cs_en.mqxlz", "word_bilingual_cs_en.mqxlz"])
def test_live_preview(name):
    f = PRIVATE / name
    if not f.exists():
        pytest.skip("private sample not present")
    d = mqxlz.read(f)
    h = preview.render(d, "t")
    assert h and h.count("data-sidx=") == len(d.pairs) and "LAB1<" not in h and "<script" not in h.lower()
    assert preview.render(d, "s") != h
