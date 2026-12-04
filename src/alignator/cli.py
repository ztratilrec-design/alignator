"""Command line: alignator info | check | estimate | roundtrip."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from . import __version__, report
from .check import SEVERITY_NAME, check
from .estimate import estimate
from .formats import read


def _out_path(src: str, given: str | None, suffix: str) -> Path:
    if given:
        return Path(given)
    p = Path(src)
    return p.with_name(p.stem + suffix)


def cmd_info(a) -> int:
    doc = read(a.file)
    print(f"File:        {doc.name}")
    print(f"Format:      {doc.format}")
    print(f"Languages:   {doc.source_lang} → {doc.target_lang}")
    print(f"Description: {doc.description or '—'}")
    print(f"Keywords:    {', '.join(doc.keywords) or '—'}")
    print(f"Pairs:       {len(doc.pairs)}")
    return 0


def cmd_check(a) -> int:
    doc = read(a.file)
    results = check(doc)
    flagged = [r for r in results if r.flags]
    codes = Counter(f.code for r in results for f in r.flags)
    sev = Counter(SEVERITY_NAME[r.max_severity] for r in flagged)
    print(f"{doc.name}: {len(doc.pairs)} pairs, {len(flagged)} flagged "
          f"(high {sev['high']}, medium {sev['medium']}, low {sev['low']})")
    for c, k in codes.most_common():
        print(f"  {c:<13}{k}")
    if a.json:
        data = [{"index": r.index, "id": doc.pairs[r.index].id, "flags": [f.as_dict() for f in r.flags]}
                for r in flagged]
        Path(a.json).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"JSON:   {a.json}")
    if not a.no_report:
        out = _out_path(a.file, a.output, ".report.html")
        report.write(doc, results, out)
        print(f"Report: {out}")
    return 1 if a.fail_on and any(r.max_severity >= {"low": 1, "medium": 2, "high": 3}[a.fail_on]
                                  for r in flagged) else 0


def cmd_estimate(a) -> int:
    doc = read(a.file)
    results = check(doc)
    for scope in (["flagged", "all"] if a.scope == "both" else [a.scope]):
        e = estimate(doc, results, scope)
        label = "flagged rows + context" if scope == "flagged" else "whole file"
        print(f"Deep check, {label}: {e.rows} rows in {e.windows} requests")
        print(f"  input  ≈ {e.input_tokens:,} tokens (+ {e.cached_prompt_tokens:,} prompt tokens, cacheable)")
        print(f"  output ≈ {e.output_tokens:,} tokens")
        if a.price_in is not None and a.price_out is not None:
            print(f"  cost   ≈ {e.cost(a.price_in, a.price_out, a.price_cached):.4f} "
                  f"(at {a.price_in}/{a.price_out} per million input/output tokens)")
    print("Estimates are approximate (±30%). Nothing was sent.")
    return 0


def cmd_roundtrip(a) -> int:
    from .formats import mqxlz
    import zipfile

    doc = mqxlz.read(a.file)
    with zipfile.ZipFile(a.file) as z:
        original = z.read(doc.container["inner"])
    same = mqxlz.to_bytes(doc) == original
    for p in doc.pairs:
        p.dirty = True
    doc.header_dirty = True
    regen = mqxlz.to_bytes(doc) == original
    print(f"unchanged save identical:      {'yes' if same else 'NO'}")
    print(f"full re-serialization identical: {'yes' if regen else 'NO'}")
    return 0 if same else 1


def cmd_edit(a) -> int:
    from .server import serve

    serve(a.file, port=a.port, open_browser=not a.no_browser, window=a.window, user=a.user)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="alignator", description="Check bilingual alignments.")
    ap.add_argument("--version", action="version", version=f"alignator {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="show file metadata")
    s.add_argument("file")
    s.set_defaults(fn=cmd_info)

    s = sub.add_parser("check", help="run deterministic checks and write an HTML report")
    s.add_argument("file")
    s.add_argument("-o", "--output", help="report path (default: <file>.report.html)")
    s.add_argument("--json", help="also write findings as JSON")
    s.add_argument("--no-report", action="store_true")
    s.add_argument("--fail-on", choices=["low", "medium", "high"], help="exit 1 if a flag of this severity exists")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("estimate", help="estimate tokens for an AI deep check (sends nothing)")
    s.add_argument("file")
    s.add_argument("--scope", choices=["flagged", "all", "both"], default="both")
    s.add_argument("--price-in", type=float, help="price per million input tokens")
    s.add_argument("--price-out", type=float, help="price per million output tokens")
    s.add_argument("--price-cached", type=float, help="price per million cached prompt tokens")
    s.set_defaults(fn=cmd_estimate)

    s = sub.add_parser("edit", help="open the alignment editor (local, in your browser)")
    s.add_argument("file", nargs="?", help="file to open (or use File > Open in the editor)")
    s.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    s.add_argument("--no-browser", action="store_true", help="only print the address")
    s.add_argument("--window", action="store_true", help="open in a native window (needs: pip install pywebview)")
    s.add_argument("--user", help="user name written into changed units (default: your login name)")
    s.set_defaults(fn=cmd_edit)

    s = sub.add_parser("roundtrip", help="verify the file is written back unchanged")
    s.add_argument("file")
    s.set_defaults(fn=cmd_roundtrip)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
