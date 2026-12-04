"""Readers and writers for bilingual formats, all producing/consuming BiDoc."""
from __future__ import annotations

from pathlib import Path

from ..model import BiDoc
from . import mqxlz

READERS = {".mqxlz": mqxlz.read}
WRITERS = {".mqxlz": mqxlz.write}


def read(path: str | Path) -> BiDoc:
    ext = Path(path).suffix.lower()
    if ext not in READERS:
        raise ValueError(f"unsupported format: {ext} (supported: {', '.join(READERS)})")
    return READERS[ext](path)


def write(doc: BiDoc, path: str | Path) -> None:
    ext = Path(path).suffix.lower()
    if ext not in WRITERS:
        raise ValueError(f"cannot write {ext} (supported: {', '.join(WRITERS)})")
    WRITERS[ext](doc, path)
