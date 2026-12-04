from pathlib import Path

from alignator.check import check, numbers
from alignator.estimate import estimate
from alignator.formats import mqxlz
from alignator.report import build

FIX = Path(__file__).parent / "fixtures" / "ecb_gc210625_en_cs.mqxlz"


def flags_by_id():
    d = mqxlz.read(FIX)
    return d, {d.pairs[r.index].id: {f.code for f in r.flags} for r in check(d) if r.flags}


def test_number_normalisation():
    assert numbers("1,234.5 and 2021") == numbers("1 234,5 a 2021")
    assert numbers("26 May 2021") == numbers("26. května 2021")


def test_known_misalignments_found():
    _, f = flags_by_id()
    # Czech splits one English sentence in two; memoQ left a 0:1 orphan.
    assert "EMPTY_SOURCE" in f["709"]
    assert "SHIFT" in f["710"]
    # Missing full stop in Czech: sentence 1 of EN 740 sits in CS 739.
    assert "SHIFT" in f["739"] and "SHIFT" in f["740"]


def test_noise_is_limited():
    d, f = flags_by_id()
    assert len(f) <= 25
    assert "235" not in f  # "PRESS RELEASE" is headline caps, not an acronym


def test_report_and_estimate():
    d = mqxlz.read(FIX)
    res = check(d)
    html = build(d, res)
    assert html.startswith("<!DOCTYPE html>") and "</script>" in html
    e = estimate(d, res, "flagged")
    a = estimate(d, res, "all")
    assert 0 < e.input_tokens < a.input_tokens
