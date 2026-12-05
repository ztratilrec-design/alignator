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
        '<note>Check the term &amp; "style"</note>\n'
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
    assert p.notes == ['Check the term & "style"']
    assert preview.comments(p) == [{"text": 'Check the term & "style"', "who": ""}]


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


def _zip_preview(files: dict) -> bytes:
    import base64
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, t in files.items():
            z.writestr(n, t)
    return (b'<mq:externalparts xmlns:mq="MQXliff-ExternalParts"><mq:preview>'
            + base64.b64encode(buf.getvalue()) + b"</mq:preview></mq:externalparts>")


def test_table_preview_parts_css_and_bullets():
    from alignator.model import BiDoc, Pair, Side
    head = '<html><head><link href="TMXPreview.css" rel="stylesheet" /></head><body>'
    page0 = head + '<p><span style="font-family:Symbol"></span></p><td><span data-labIdx="0" x="y">LAB0</span></td></body></html>'
    page1 = '<html><head></head><body><td><span data-labIdx="1">LAB1</span></td></body></html>'
    skel = _zip_preview({"doc0.html": page0, "doc1.htmlp": page1, "doc0.repl": "",
                         "TMXPreview.css": "tr.source{background:#d6e3bc;background-image:url(file:///x.png)}"})
    pairs = [Pair(str(i), Side(["src"]), Side([f"target {i}"]), {"mq:firstlabel": str(i)}) for i in range(2)]
    d = BiDoc("x", "en", "cs", pairs, container={"others": {"skeleton.xml": skel}})
    h = preview.render(d, "t")
    assert 'data-sidx="0">target 0<' in h and 'data-sidx="1">target 1<' in h
    assert "•" in h and "#d6e3bc" in h and "file:" not in h and "<link" not in h


def test_text_quotes_and_tagged_whitespace_written_as_memoq_does():
    unit = ('<trans-unit id="2">\n<source>Hodnota (dále jen "cena")</source>\n<target>Value ("price")</target>\n'
            '<mq:sourcemeta mq:id="a" mq:firstlabel="2" mq:lastlabel="2" mq:structpos="1"><mq:startingws xml:space="preserve" />\n'
            '<mq:endingws xml:space="preserve"><bpt id="1" ctype="bold">{}</bpt> <ept id="1">{}</ept></mq:endingws>\n'
            '<mq:splitposlist /></mq:sourcemeta>\n</trans-unit>')
    p = mqxlz.parse_unit(unit)
    p.source.changed = True
    assert p.source.meta["endingws"] == " "
    assert mqxlz.serialize_unit(p, "\n") == unit


def test_formatting_is_not_a_tag_issue():
    from alignator.check.signals import format_profile, tag_profile
    from alignator.server import _tokens
    p = mqxlz.parse_unit(UNIT)
    assert sorted(n for (_, n) in tag_profile(p.source)) == ["rpr", "rpr"]
    assert sorted(format_profile(p.source)) == ["b", "u"]
    flags = [t[3] for t in _tokens(p.source) if not isinstance(t, str)]
    assert flags == [1, 0, 1, 0, 1, 1, 0]   # b, rpr, u, tab, /b, /u, /rpr
