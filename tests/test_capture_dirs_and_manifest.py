"""Captures into user-allowed folders, and the figure manifest.

Found on a live run (PT 9.2.0, Windows): `pt_ui_capture(output_dir="D:\\book\\figures\\_incoming")`
saved to `~/PacketTracerMCP/D__book_figures__incoming/` without a word. A book
or course repo keeps its figures in its own tree, so the user can now name the
folders captures may go to (`PT_MCP_CAPTURE_DIRS`); anything else absolute is
refused out loud instead of being renamed.
"""

from __future__ import annotations

import json
import os

import pytest

from src.packet_tracer_mcp.adapters.mcp.panel_support import screenshot_path
from src.packet_tracer_mcp.shared.figure_manifest import update_manifest
from src.packet_tracer_mcp.shared.utils import (
    CAPTURE_DIRS_ENV, allowed_capture_dirs, capture_dir,
)


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    wd = tmp_path / "workdir"
    wd.mkdir()
    monkeypatch.chdir(wd)
    monkeypatch.delenv(CAPTURE_DIRS_ENV, raising=False)
    return wd


def test_relative_output_dir_still_lands_in_the_workdir(workdir):
    target = capture_dir("../out", fallback="screenshots")
    assert target.is_relative_to(workdir.resolve())


def test_absolute_dir_is_refused_when_nothing_is_allowed(workdir, tmp_path):
    outside = tmp_path / "book" / "figures"
    outside.mkdir(parents=True)
    with pytest.raises(ValueError) as exc:
        capture_dir(str(outside))
    assert CAPTURE_DIRS_ENV in str(exc.value)


def test_absolute_dir_inside_an_allowed_folder_is_used(workdir, tmp_path, monkeypatch):
    figures = tmp_path / "book" / "figures"
    (figures / "_incoming").mkdir(parents=True)
    monkeypatch.setenv(CAPTURE_DIRS_ENV, str(figures))
    assert capture_dir(str(figures / "_incoming")) == (figures / "_incoming").resolve()
    assert capture_dir(str(figures)) == figures.resolve()


def test_absolute_dir_outside_the_allowed_folders_is_refused(workdir, tmp_path, monkeypatch):
    figures = tmp_path / "book" / "figures"
    figures.mkdir(parents=True)
    other = tmp_path / "elsewhere"
    other.mkdir()
    monkeypatch.setenv(CAPTURE_DIRS_ENV, str(figures))
    with pytest.raises(ValueError):
        capture_dir(str(other))
    # ".." may not climb out of an allowed folder.
    with pytest.raises(ValueError):
        capture_dir(str(figures / ".." / ".." / "elsewhere"))


def test_several_allowed_folders_and_junk_entries(workdir, tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    raw = os.pathsep.join([str(a), "", "relative/folder", str(tmp_path / "missing"), f'"{b}"'])
    monkeypatch.setenv(CAPTURE_DIRS_ENV, raw)
    assert allowed_capture_dirs() == [a.resolve(), b.resolve()]


def test_screenshot_path_uses_the_allowed_folder(workdir, tmp_path, monkeypatch):
    figures = tmp_path / "figures" / "_incoming"
    figures.mkdir(parents=True)
    monkeypatch.setenv(CAPTURE_DIRS_ENV, str(tmp_path / "figures"))
    p = screenshot_path("fig-07-21-rip-routes", str(figures))
    assert p == figures.resolve() / "fig-07-21-rip-routes.png"
    # The file name is still one safe component.
    q = screenshot_path("../../escape", str(figures))
    assert q.parent == figures.resolve()


# ---------------------------------------------------------------------------
# manifest.json
# ---------------------------------------------------------------------------

def _entry(file, figure_id="7.21", caption="Figure 7.21. RIP routes on BR1-RTR1."):
    return {"file": file, "figure_id": figure_id, "caption": caption, "window": "BR1-RTR1",
            "method": "pt_ui_capture", "width": 800, "height": 600, "captured_at": "2026-12-31"}


def test_manifest_is_created_and_appended(tmp_path):
    path = update_manifest(tmp_path, _entry("fig-07-21-a.png"))
    update_manifest(tmp_path, _entry("fig-07-22-b.png", "7.22", "Figure 7.22. Second."))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == "manifest.json"
    assert [e["file"] for e in data] == ["fig-07-21-a.png", "fig-07-22-b.png"]
    assert data[0]["caption"].startswith("Figure 7.21.")


def test_manifest_replaces_the_entry_of_a_retaken_capture(tmp_path):
    update_manifest(tmp_path, _entry("fig-07-21-a.png", caption="old"))
    update_manifest(tmp_path, _entry("fig-07-22-b.png"))
    path = update_manifest(tmp_path, _entry("fig-07-21-a.png", caption="new"))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data) == 2
    assert [e["caption"] for e in data if e["file"] == "fig-07-21-a.png"] == ["new"]


def test_manifest_keeps_entries_written_by_another_tool(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps([{"file": "old.png", "method": "window", "extra": 1}]), encoding="utf-8")
    path = update_manifest(tmp_path, _entry("new.png"))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data[0] == {"file": "old.png", "method": "window", "extra": 1}


def test_manifest_that_is_not_a_list_is_left_alone(tmp_path):
    bad = tmp_path / "manifest.json"
    bad.write_text('{"not": "a list"}', encoding="utf-8")
    with pytest.raises(ValueError):
        update_manifest(tmp_path, _entry("new.png"))
    assert bad.read_text(encoding="utf-8") == '{"not": "a list"}'


# ---------------------------------------------------------------------------
# pt_ui_capture
# ---------------------------------------------------------------------------

from tests.test_device_panel import FakePresenter, _tools  # noqa: E402


def test_pt_ui_capture_records_a_figure_in_the_allowed_folder(workdir, tmp_path, monkeypatch):
    incoming = tmp_path / "figures" / "_incoming"
    incoming.mkdir(parents=True)
    monkeypatch.setenv(CAPTURE_DIRS_ENV, str(tmp_path / "figures"))
    presenter = FakePresenter()
    call, _, _ = _tools(tmp_path, presenter)
    out = json.loads(call("pt_ui_capture", device="BR1-RTR1", filename="fig-07-21-rip-routes",
                          output_dir=str(incoming), figure_id="7.21",
                          caption="Figure 7.21. RIP routes on BR1-RTR1."))
    assert presenter.captured == [incoming.resolve() / "fig-07-21-rip-routes.png"]
    manifest = json.loads((incoming / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == [{
        "file": "fig-07-21-rip-routes.png", "figure_id": "7.21",
        "caption": "Figure 7.21. RIP routes on BR1-RTR1.", "window": "BR1-RTR1",
        "method": "pt_ui_capture", "width": 10, "height": 10,
        "captured_at": manifest[0]["captured_at"],
    }]
    assert out["manifest"].endswith("manifest.json")


def test_pt_ui_capture_without_figure_fields_writes_no_manifest(workdir, tmp_path):
    call, _, _ = _tools(tmp_path, FakePresenter())
    out = json.loads(call("pt_ui_capture", device="R1", filename="plain"))
    assert "manifest" not in out
    assert not list(workdir.rglob("manifest.json"))


def test_pt_ui_capture_refuses_a_folder_the_user_did_not_allow(workdir, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    presenter = FakePresenter()
    call, _, _ = _tools(tmp_path, presenter)
    out = call("pt_ui_capture", device="R1", filename="x", output_dir=str(outside))
    assert out.startswith("Could not capture") and CAPTURE_DIRS_ENV in out
    assert presenter.captured == [], "nothing may be captured into a renamed folder"


def test_pt_ui_capture_rejects_a_caption_with_a_line_break(workdir, tmp_path):
    presenter = FakePresenter()
    call, _, _ = _tools(tmp_path, presenter)
    out = call("pt_ui_capture", device="R1", filename="x", caption="one\ntwo")
    assert "Validation failed" in out and presenter.captured == []
