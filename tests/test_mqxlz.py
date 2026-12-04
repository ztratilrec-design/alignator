import zipfile
from pathlib import Path

from alignator.formats import mqxlz
from alignator.model import Tag

FIX = Path(__file__).parent / "fixtures" / "ecb_gc210625_en_cs.mqxlz"


def original_bytes():
    return zipfile.ZipFile(FIX).read("document.mqxliff")


def test_read_metadata():
    d = mqxlz.read(FIX)
    assert d.source_lang == "en" and d.target_lang == "cs"
    assert d.keywords == ["ecb", "governing_council_decision", "2021"]
    assert d.description == ""
    assert len(d.pairs) == 837


def test_unchanged_roundtrip_is_byte_identical():
    assert mqxlz.to_bytes(mqxlz.read(FIX)) == original_bytes()


def test_full_reserialization_is_byte_identical():
    d = mqxlz.read(FIX)
    for p in d.pairs:
        p.dirty = True
    d.header_dirty = True
    assert mqxlz.to_bytes(d) == original_bytes()


def test_inline_tags_parsed():
    d = mqxlz.read(FIX)
    tgt = d.pairs[0].target
    nbsp = [t for t in tgt.tokens if isinstance(t, Tag)]
    assert nbsp and nbsp[0].is_nbsp
    assert "rozhodnutí o stanovení" in tgt.plain()


def test_empty_side():
    d = mqxlz.read(FIX)
    p = next(p for p in d.pairs if p.id == "709")
    assert p.source.is_empty and not p.target.is_empty and not p.source.raw_meta


def test_metadata_edit_and_write(tmp_path):
    d = mqxlz.read(FIX)
    d.description = "ECB Governing Council decisions, June 2021 & more"
    d.keywords.append("test")
    d.header_dirty = True
    out = tmp_path / "x.mqxlz"
    mqxlz.write(d, out)
    d2 = mqxlz.read(out)
    assert d2.description == d.description
    assert d2.keywords[-1] == "test"
    assert len(d2.pairs) == 837


def test_text_edit_roundtrip(tmp_path):
    d = mqxlz.read(FIX)
    p = d.pairs[1]
    p.target.tokens = ["Upravený text <s> \"uvozovky\" & ampersand"]
    p.dirty = True
    out = tmp_path / "x.mqxlz"
    mqxlz.write(d, out)
    d2 = mqxlz.read(out)
    assert d2.pairs[1].target.plain() == "Upravený text <s> \"uvozovky\" & ampersand"
    assert d2.pairs[2].raw == d.pairs[2].raw
