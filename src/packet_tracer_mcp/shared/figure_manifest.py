"""`manifest.json`: what each capture in a folder shows.

A book or a course keeps figure numbers and captions next to the images, so a
capture taken months earlier can still be matched to its place in the text.
The file is a JSON list with one entry per image; taking a capture again
replaces its entry (matched by file name) and leaves the others untouched,
including entries written by other tools.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

MANIFEST_NAME = "manifest.json"


def update_manifest(folder: Path, entry: dict) -> Path:
    """Add `entry` to `folder`'s manifest, replacing the one with the same `file`.

    Raises ValueError when the existing manifest is not a JSON list: it is
    someone else's file then, and it is left exactly as it is.
    """
    path = Path(folder) / MANIFEST_NAME
    entries: list = []
    if path.exists():
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path} is not valid JSON ({exc})") from exc
        if not isinstance(entries, list):
            raise ValueError(f"{path} is not a JSON list")
    entries = [e for e in entries if not (isinstance(e, dict) and e.get("file") == entry["file"])]
    entries.append(entry)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def figure_entry(file: str, figure_id: str, caption: str, window: str, info: dict,
                 captured_at: str | None = None) -> dict:
    """The manifest entry of one capture. Empty figure_id/caption are left out."""
    entry: dict = {"file": file}
    if figure_id.strip():
        entry["figure_id"] = figure_id.strip()
    if caption.strip():
        entry["caption"] = caption.strip()
    entry["window"] = window.strip() or "Cisco Packet Tracer"
    entry["method"] = "pt_ui_capture"
    entry["width"] = info.get("width")
    entry["height"] = info.get("height")
    entry["captured_at"] = captured_at or time.strftime("%Y-%m-%d")
    return entry
