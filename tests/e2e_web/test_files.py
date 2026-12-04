# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Downloads, Load and Save, autosave and Reset (PRD FR-28, FR-30, FR-31, FR-32).

The tests click the page's own buttons and choose files through the browser's file chooser,
as a person would, and compare each downloaded file with the core's output for the same
values: the PDF and the design file byte for byte, the STL by its volume and bounding box
(PRD section 7, "Web"). A few tests serve a changed copy of the bridge through Playwright's
routing (a test double at the network level, not a page hook) to slow updates down, raise
inside the bridge or abort the engine, for chosen inputs.
"""

import datetime
import json
import re
import struct
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

import pdf_tools
from conftest import (FILE_FAULTS, FRAME, core_text, core_type_problem, download, expect_downloads,
                      field, open_ready, retype, screenshot, serve_bridge, slow, wait_ready,
                      wait_text)
from playwright.sync_api import expect
from test_cli import HUGE

from sabcad.cli import design_from_text
from sabcad.design_io import FORMAT_VERSION, to_json
from sabcad.drawing.sheet import make_pdf
from sabcad.model import warning_line
from sabcad.params import defaults
from sabcad.validate import check, safe_name
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.web

SEAT_ANGLE = "Seat tube angle (deg)"
HEAD_ANGLE = "Head tube angle (deg)"
DESIGN_NAME = "Design name"
DATA = "**/engine/pythonscad.data"
STORE = "sabcad.values"
FILE_PROBLEMS = "#file-problems"
UNREADABLE = "Saved values were unreadable; defaults restored"
AUTOSAVE_OFF = "Autosave is off in this browser"


# --- driving the page ---------------------------------------------------------------------

def _keep_intercepting(chooser) -> None:
    """A file-chooser listener that does nothing (see `load`)."""


def load(page, path: Path) -> None:
    """Choose a file with Load JSON, through the browser's file chooser.

    A listener stays on the page so that Playwright intercepts file choosers for the page's
    life: around each `expect_file_chooser` alone, it turns interception on and off without
    waiting for the browser, and in Firefox a chooser opened while it is off is never
    answered and blocks every later one. Adding the listener again is harmless."""
    page.on("filechooser", _keep_intercepting)
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Load JSON", exact=True).click()
    chooser.value.set_files(path)


SHOWN = """() => Object.fromEntries(
  [...document.querySelectorAll('#inputs [name]')].map((e) => [e.name, e.value]))"""
BUTTONS = """() => ['download-pdf', 'download-stl', 'save-json', 'load-json'].map(
  (id) => document.getElementById(id).disabled)"""


def shown(page) -> dict:
    """What every input shows, by parameter name."""
    return page.evaluate(SHOWN)


def as_shown(values: dict) -> dict:
    """Values as the form shows them: numbers to two decimals, text as it is (FR-27)."""
    return {name: f"{v:.2f}" if isinstance(v, float) else v for name, v in values.items()}


def stored(page):
    """The autosaved values (FR-31), parsed; None if nothing is stored."""
    text = page.evaluate(f"() => localStorage.getItem('{STORE}')")
    return None if text is None else json.loads(text)


def update_id(page):
    return page.locator("#drawing").get_attribute("data-update-id")


def refused_text(heading: str, problems: list[str]) -> str:
    return "\n".join([heading] + [f"- {p}" for p in problems])


# --- reading STL files (PRD section 7: volume and bounding box, any triangulation) --------

def triangles(data: bytes) -> list[tuple[float, ...]]:
    """Each triangle's nine vertex coordinates, from a binary or an ASCII STL."""
    if len(data) >= 84:
        (count,) = struct.unpack_from("<I", data, 80)
        if len(data) == 84 + 50 * count:
            return [struct.unpack_from("<9f", data, 84 + 50 * i + 12) for i in range(count)]
    coords = [float(c) for vertex in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
              for c in vertex]
    return [tuple(coords[i:i + 9]) for i in range(0, len(coords), 9)]


def volume(tris) -> float:
    """The enclosed volume in mm³: the sum of the signed tetrahedra each triangle makes with
    the origin."""
    total = 0.0
    for ax, ay, az, bx, by, bz, cx, cy, cz in tris:
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6


def bounding_box(tris) -> list[float]:
    """[min x, min y, min z, max x, max y, max z] in mm."""
    axes = [[t[i] for t in tris for i in range(axis, 9, 3)] for axis in range(3)]
    return [min(a) for a in axes] + [max(a) for a in axes]


# --- PDF, STL and Save --------------------------------------------------------------------

# Two time zones whose dates differ from UTC's at complementary hours (UTC-11 before 11:00
# UTC, UTC+14 from 10:00 UTC), so at any hour one of them tells the local date from UTC's.
@pytest.mark.parametrize("context_options", [{"timezone_id": "Pacific/Pago_Pago"},
                                             {"timezone_id": "Pacific/Kiritimati"}],
                         ids=["utc-11", "utc+14"])
def test_pdf_identical_to_core(page, site, context_options):
    """FR-30: the PDF is the core's `make_pdf` for the same values and date, byte for byte,
    named by the FR-15c rule (`Untitled.pdf`). The date is the browser's local date as
    YYYY-MM-DD, read back from the title block (`pdftotext`)."""
    zone = ZoneInfo(context_options["timezone_id"])
    open_ready(page, site)
    before = datetime.datetime.now(zone).date().isoformat()
    got = download(page, "PDF")
    after = datetime.datetime.now(zone).date().isoformat()
    assert got.suggested_filename == safe_name("Untitled") + ".pdf" == "Untitled.pdf"
    pdf = Path(got.path())
    dates = set(re.findall(r"Date: (\d{4}-\d{2}-\d{2})", pdf_tools.text(pdf)))
    assert len(dates) == 1, dates
    date = dates.pop()
    assert date in (before, after)
    values = defaults()
    frame, problems = check(values)
    assert problems == []
    assert pdf.read_bytes() == make_pdf(frame, values, date)


@pytest.mark.pythonscad
def test_stl_valid_and_same_volume(page, site, tmp_path):
    """FR-30: the STL passes `check_stl` and equals the native STL of the same values
    geometrically: volume within 0.5 mm³ and bounding box within 0.001 mm (the triangulation
    may differ). It is named by the FR-15c rule."""
    from sabcad_3d.solids import stl_bytes  # needs the pythonscad module

    open_ready(page, site)
    got = download(page, "STL")
    assert got.suggested_filename == safe_name("Untitled") + ".stl"
    web = Path(got.path())
    check_stl(web)
    values = defaults()
    frame, problems = check(values)
    assert problems == []
    native = triangles(stl_bytes(frame, values, tmp_path))
    downloaded = triangles(web.read_bytes())
    assert volume(downloaded) == pytest.approx(volume(native), abs=0.5)
    assert volume(native) > 0
    assert bounding_box(downloaded) == pytest.approx(bounding_box(native), abs=0.001)


def test_save_identical(page, site):
    """FR-30: after typing, Save JSON downloads `to_json` of the values, byte for byte (the
    numbers went through JavaScript, which writes 74.5 and 70.0 as 74.5 and 70), named
    `<safe_name(design_name)>.sabcad.json` (FR-15c)."""
    values = {**defaults(), "seat_angle": 74.5, "design_name": "Shop frame #2"}
    open_ready(page, site)
    retype(field(page, SEAT_ANGLE), "74.50")
    retype(field(page, DESIGN_NAME), "Shop frame #2")
    wait_text(page, "#numbers", core_text(values))
    got = download(page, "Save JSON")
    assert got.suggested_filename == safe_name("Shop frame #2") + ".sabcad.json"
    assert got.suggested_filename == "Shop_frame__2.sabcad.json"
    assert Path(got.path()).read_bytes() == to_json(values).encode("utf-8")


# The bridge, slowed: each update takes 1 s more, so a button can be clicked before the
# update for what was just typed has come back.
SLOW_UPDATE = slow(1.0)
# Counts the requests the page sends to the worker, by op (a test init script).
COUNT_OPS = """
window.__ops = [];
const post = Worker.prototype.postMessage;
Worker.prototype.postMessage = function (message, ...rest) {
  window.__ops.push(message && message.op);
  return post.call(this, message, ...rest);
};
"""


def test_stl_cache_follows_values(page, site):
    """FR-28, FR-30: an STL already made for the values shown is downloaded again without
    asking the engine. Once the values change, the STL is made anew, even when STL is clicked
    at once, while the update for the new values is still on its way (updates slowed by 1 s)
    and the drawing still shows the old values: a stale STL is never downloaded."""
    serve_bridge(page, SLOW_UPDATE)
    page.add_init_script(COUNT_OPS)
    open_ready(page, site)
    first = Path(download(page, "STL").path()).read_bytes()
    again = Path(download(page, "STL").path()).read_bytes()
    assert again == first
    assert page.evaluate("window.__ops").count("stl") == 1
    shown = update_id(page)
    retype(field(page, SEAT_ANGLE), "74.50")
    assert update_id(page) == shown, "the update for 74.50 is still on its way"
    changed = download(page, "STL")
    assert page.evaluate("window.__ops").count("stl") == 2
    check_stl(Path(changed.path()))
    assert Path(changed.path()).read_bytes() != first
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))


# Save JSON takes the PDF's path through the page (download), so it has no case of its own.
@pytest.mark.parametrize("button, what", [("PDF", "the PDF"), ("STL", "the STL")],
                         ids=["pdf", "stl"])
def test_download_follows_bridge_reply(page, site, button, what):
    """FR-30: a download uses the form's values at the click and the bridge's answer, not
    the button's state. Clicked right after typing Head tube angle 95, while the button is
    still enabled, the bridge refuses: its problems show under "Could not make <file>:" and
    nothing downloads."""
    serve_bridge(page, SLOW_UPDATE)
    open_ready(page, site)
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    retype(field(page, HEAD_ANGLE), "95")
    page.get_by_role("button", name=button, exact=True).click()
    _, problems = check({**defaults(), "head_angle": 95.0})
    wait_text(page, FILE_PROBLEMS, refused_text(f"Could not make {what}:",
                                                [p.message for p in problems]))
    expect(page.locator(FILE_PROBLEMS)).to_be_visible()
    wait_text(page, "#problems", core_text({**defaults(), "head_angle": 95.0}))
    expect_downloads(page, enabled=False)
    assert downloads == []


def test_pdf_page_too_large_is_a_problem(page, site, tmp_path):
    """FR-16, FR-21, FR-30: a valid design whose PDF page would exceed 5000 mm is a problem
    with the design, not an internal error: it shows under "Could not make the PDF:" in the
    command line's words. Nothing downloads, and the frame stays valid, its downloads
    enabled."""
    design = tmp_path / "huge.sabcad.json"
    design.write_text(to_json(HUGE), encoding="utf-8")
    open_ready(page, site)
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    load(page, design)
    wait_text(page, "#numbers", core_text(HUGE))
    page.get_by_role("button", name="PDF", exact=True).click()
    wait_text(page, FILE_PROBLEMS, refused_text("Could not make the PDF:", [
        "PDF not built (PageTooLarge: page would be 5795 x 1934 mm; the limit is "
        "5000 mm per side)"]))
    expect(page.locator(FILE_PROBLEMS)).to_be_visible()
    expect(page.locator("#internal-error")).to_be_hidden()
    expect(page.locator("#drawing")).not_to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=True)
    expect(page.get_by_role("button", name="PDF", exact=True)).not_to_have_attribute(
        "aria-busy", "true")
    assert downloads == []


def test_pdf_with_two_warnings(page, site, tmp_path):
    """FR-30, FR-5a, FR-21, FR-32: a design carrying two warnings, (a) and (b) (butted stays
    overlapping the seat tube 15 mm), downloads its PDF, not "Internal error": each of its
    four pages carries both warning lines (Poppler reads them), and it is the core's
    `make_pdf` for the same values and date, byte for byte."""
    values = {**defaults(), "ss_top_style": "butted", "ss_overlap": 15.0}
    frame, problems = check(values)
    assert problems == []
    lines = [warning_line(w.message) for w in frame.warnings]
    assert [line[:28] for line in lines] == ["Warning: Butted seat stays o",
                                             "Warning: The seat stays cros"]
    design = tmp_path / "warned.sabcad.json"
    design.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    load(page, design)
    wait_text(page, "#numbers", core_text(values))
    wait_text(page, "#warnings", "\n".join(lines))
    pdf = Path(download(page, "PDF").path())
    expect(page.locator("#internal-error")).to_be_hidden()
    expect(page.locator(FILE_PROBLEMS)).to_be_hidden()
    for number in (1, 2, 3, 4):
        text = " ".join(pdf_tools.text(pdf, number).split())
        for line in lines:
            assert line in text, (number, line)
    [date] = set(re.findall(r"Date: (\d{4}-\d{2}-\d{2})", pdf_tools.text(pdf)))
    assert pdf.read_bytes() == make_pdf(frame, values, date)


# Save JSON takes the PDF's path through the page (download), so it has no case of its own.
@pytest.mark.parametrize("button, fault", [
    ("PDF", "boom"), ("STL", "boom"), ("Load JSON", "boom"), ("PDF", "crash"),
], ids=["pdf-traceback", "stl-traceback", "load-traceback", "pdf-crash"])
def test_file_errors_shown(page, site, tmp_path, button, fault):
    """FR-32, FR-30: a failed file request is never swallowed. A traceback from the bridge
    shows as "Internal error" with the cause under Details, and leaves the frame's state as it
    was: the buttons' states, the frame's own problems and the greying, so one failed file
    blocks no other. A failed load does so with the form valid and with it invalid, and a
    change to the form clears the error. An engine that stops says so, with Retry. Nothing
    downloads, and the button is not left busy."""
    serve_bridge(page, FILE_FAULTS, functions=("_pdf", "_stl", "_save", "_load"))
    open_ready(page, site)
    downloads = []
    page.on("download", lambda d: downloads.append(d))
    error = page.locator("#internal-error")
    design = tmp_path / "planted.sabcad.json"
    design.write_text(to_json({**defaults(), "design_name": fault}), encoding="utf-8")
    for invalid in (False, True) if button == "Load JSON" else (False,):
        if invalid:
            retype(field(page, HEAD_ANGLE), "95")
            expect(error).to_be_hidden()
            wait_text(page, "#problems", core_text({**defaults(), "head_angle": 95.0}))
        if button == "Load JSON":
            before = page.evaluate(FRAME)
            load(page, design)
        else:
            update = update_id(page)
            retype(field(page, DESIGN_NAME), fault)
            expect(page.locator("#drawing")).not_to_have_attribute("data-update-id", update)
            before = page.evaluate(FRAME)
            page.get_by_role("button", name=button, exact=True).click()
        if fault == "crash":
            break
        expect(error).to_be_visible()
        if not invalid:
            error.get_by_text("Details").click()
        expect(page.locator("#internal-error-detail")).to_contain_text(
            "RuntimeError: a fault planted by the test")
        assert page.evaluate(FRAME) == before
        assert before["disabled"] == [invalid, invalid, invalid, False]
        if button == "PDF":
            screenshot(page, "file-error")
    if fault == "crash":
        expect(page.locator("body")).to_have_attribute("data-engine", "failed",
                                                      timeout=60_000)
        expect(page.get_by_text("The engine stopped unexpectedly")).to_be_visible()
        expect(page.get_by_role("button", name="Retry")).to_be_visible()
    expect(page.get_by_role("button", name=button, exact=True)).not_to_have_attribute(
        "aria-busy", "true")
    assert downloads == []


# --- Load ---------------------------------------------------------------------------------

def test_load_roundtrip(page, site, tmp_path):
    """FR-30: Load JSON reads a design file written by `to_json` with three values changed:
    every input shows the file's values, the numbers are the core's for them, and the values
    are autosaved (FR-31)."""
    values = {**defaults(), "seat_angle": 74.25, "bb_drop": 72.5, "design_name": "Loaded frame"}
    design = tmp_path / "Loaded_frame.sabcad.json"
    design.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    load(page, design)
    wait_text(page, "#numbers", core_text(values))
    assert shown(page) == as_shown(values)
    expect(page.locator(FILE_PROBLEMS)).to_be_hidden()
    expect_downloads(page, enabled=True)
    assert stored(page) == values


def _three_decimals(tmp_path) -> Path:
    path = tmp_path / "three.sabcad.json"
    text = to_json(defaults()).replace('"fork_rake": 45.0', '"fork_rake": 45.125')
    assert "45.125" in text
    path.write_text(text, encoding="utf-8")
    return path


def _not_json(tmp_path) -> Path:
    path = tmp_path / "notes.json"
    path.write_text("These are notes, not a design.\n", encoding="utf-8")
    return path


def _other_json(tmp_path) -> Path:
    """Valid JSON of another program's shape: an object, but not a design (FR-30)."""
    path = tmp_path / "other.json"
    path.write_text('{"fileFormatVersion": "1", "parameterSets": {}}\n', encoding="utf-8")
    return path


def _empty(tmp_path) -> Path:
    path = tmp_path / "empty.json"
    path.write_bytes(b"")
    return path


def _five_mb(tmp_path) -> Path:
    """A design with 5 MB of notes added, which is not a design key."""
    doc = json.loads(to_json(defaults()))
    doc["notes"] = "x" * (5 * 1024 * 1024)
    path = tmp_path / "big.sabcad.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert path.stat().st_size > 5 * 1024 * 1024
    return path


# The values of design format version 1, as a file or the page's autosave held them: the
# centre spacing at the BB (its old default, 48) where the inset is now, and the seat
# stays' centre spacing at the top (28.6) where the overlap, top style and cap angle are.
VERSION_1_VALUES = {**{k: v for k, v in defaults().items()
                       if k not in ("cs_inset_bb", "ss_overlap", "ss_top_style",
                                    "ss_cap_angle")},
                    "cs_spacing_bb": 48.0, "ss_spacing_top": 28.6}


def _version_1(tmp_path) -> Path:
    """A design file of format version 1 (FR-13, FR-5): refused with the message naming the
    version, never read with the default inset."""
    path = tmp_path / "old.sabcad.json"
    text = json.dumps({"format_version": 1, "values": VERSION_1_VALUES}, indent=2)
    path.write_text(text, encoding="utf-8")
    assert f"format_version: expected {FORMAT_VERSION}, got 1" in design_from_text(text)[2]
    return path


# The values of design format version 2, as a file or the page's autosave held them: the
# inset is there, but the seat stays' centre spacing at the top (28.6) is where the overlap,
# top style and cap angle are now.
VERSION_2_VALUES = {**{k: v for k, v in defaults().items()
                       if k not in ("ss_overlap", "ss_top_style", "ss_cap_angle")},
                    "ss_spacing_top": 28.6}


def _version_2(tmp_path) -> Path:
    """A design file of format version 2 (FR-13, FR-5a): refused with the message naming the
    version, never read with the default overlap."""
    path = tmp_path / "old.sabcad.json"
    text = json.dumps({"format_version": 2, "values": VERSION_2_VALUES}, indent=2)
    path.write_text(text, encoding="utf-8")
    assert f"format_version: expected {FORMAT_VERSION}, got 2" in design_from_text(text)[2]
    return path


# The values of design format version 3: today's defaults without the two dropout styles.
VERSION_3_VALUES = {k: v for k, v in defaults().items()
                    if k not in ("rear_dropout", "front_dropout")}


def _version_3(tmp_path) -> Path:
    """A design file of format version 3 (FR-13): refused with the message naming the
    version, never read with the default dropout styles."""
    path = tmp_path / "old.sabcad.json"
    text = json.dumps({"format_version": 3, "values": VERSION_3_VALUES}, indent=2)
    path.write_text(text, encoding="utf-8")
    assert f"format_version: expected {FORMAT_VERSION}, got 3" in design_from_text(text)[2]
    return path


@pytest.mark.parametrize("make", [_three_decimals, _not_json, _other_json, _empty, _five_mb,
                                  _version_1, _version_2, _version_3],
                         ids=["three-decimals", "not-json", "other-json", "empty", "5-mb",
                              "version-1", "version-2", "version-3"])
def test_load_refusals(page, site, tmp_path, make):
    """FR-30, FR-15b: a file that is not a valid design is refused. Its problems show, as the
    core words them, under "Could not load <file name>:"; every input is unchanged; and the
    download buttons keep the state they had, both while the form is valid (enabled) and
    while it is not (disabled)."""
    path = make(tmp_path)
    _, _, problems = design_from_text(path.read_text(encoding="utf-8"))
    assert problems
    expected = refused_text(f"Could not load {path.name}:", problems)
    open_ready(page, site)
    for invalid in (False, True):
        if invalid:
            retype(field(page, HEAD_ANGLE), "95")
            wait_text(page, "#problems", core_text({**defaults(), "head_angle": 95.0}))
            expect(page.locator(FILE_PROBLEMS)).to_be_hidden()
            expect_downloads(page, enabled=False)
        inputs, buttons, update = shown(page), page.evaluate(BUTTONS), update_id(page)
        load(page, path)
        wait_text(page, FILE_PROBLEMS, expected)
        expect(page.locator(FILE_PROBLEMS)).to_be_visible()
        assert shown(page) == inputs
        assert page.evaluate(BUTTONS) == buttons == [invalid, invalid, invalid, False]
        assert update_id(page) == update, "a refused load sends no update"
        if not invalid and make is _three_decimals:
            screenshot(page, "load-refused")


# --- Autosave and Reset (FR-31) -----------------------------------------------------------

def test_autosave_survives_reload(page, site):
    """FR-31: a typed value is kept in localStorage and is back in the form after a reload,
    before the engine is ready (its data held back); once ready, the numbers are the core's
    for it."""
    values = {**defaults(), "seat_angle": 74.5}
    open_ready(page, site)
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text(values))
    assert stored(page) == values
    held = []
    page.route(DATA, lambda route: held.append(route))
    page.reload()
    deadline = time.monotonic() + 30
    while not held and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert held, "the engine never asked for its data"
    expect(field(page, SEAT_ANGLE)).to_have_value("74.50")
    expect(page.locator("body")).to_have_attribute("data-engine", "loading")
    # Release the held request before unrouting: unrouting first can leave the browser to
    # release it, and continuing it then fails ("Route is already handled").
    for route in held:
        route.continue_()
    page.unroute(DATA)
    wait_ready(page)
    wait_text(page, "#numbers", core_text(values))


@pytest.mark.parametrize("label, typed, restored, name, value", [
    (HEAD_ANGLE, "95", "95.00", "head_angle", 95.0),
    (SEAT_ANGLE, "74.505", "74.505", "seat_angle", 74.505),
    (SEAT_ANGLE, "abc", "abc", "seat_angle", "abc"),
], ids=["out-of-range", "three-decimals", "not-a-number"])
def test_autosave_keeps_invalid(page, site, label, typed, restored, name, value):
    """FR-31: invalid values are kept too, and put back as they were (a format check, not
    validation): Head tube angle 95 shows as 95.00, a third decimal is not rounded away, and
    text in a number field stays text. Once the engine is ready the core's problem shows and
    the downloads are disabled."""
    values = {**defaults(), name: value}
    problem = core_type_problem(values)
    open_ready(page, site)
    retype(field(page, label), typed)
    wait_text(page, "#problems", problem)
    page.reload()
    expect(field(page, label)).to_have_value(restored)
    wait_ready(page)
    wait_text(page, "#problems", problem)
    expect_downloads(page, enabled=False)


@pytest.mark.parametrize("text, then", [
    (json.dumps({**defaults(), "colour": "red"}), "load"),
    (json.dumps({k: v for k, v in defaults().items() if k != "bb_drop"}), "reset"),
    (json.dumps({**defaults(), "seat_angle": True}), None),
    (json.dumps({**defaults(), "design_name": 5}), None),
    (json.dumps({**defaults(), "layout": "triangle"}), None),
    ("{not json", None),
], ids=["unknown-key", "missing-key", "number-field-boolean", "text-field-number",
        "not-a-choice", "not-json"])
def test_autosave_unreadable(page, site, tmp_path, text, then):
    """FR-31: stored values that fail the format check (keys other than the inputs', a value
    of the wrong type, a value that is not one of the choices, or text that is not JSON) are
    dropped with the note "Saved values were unreadable; defaults restored"; the form shows
    the defaults, which are stored. The note goes once the form holds values on purpose:
    after Reset to defaults, or after a design file loads. One case also waits for the engine:
    the numbers are the defaults'."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    page.evaluate("([key, text]) => localStorage.setItem(key, text)", [STORE, text])
    page.reload()
    note = page.get_by_text(UNREADABLE)
    expect(note).to_be_visible()
    page.wait_for_selector("#inputs details")
    assert shown(page) == as_shown(defaults())
    assert stored(page) == defaults()
    if then == "reset":
        page.get_by_text("Menu", exact=True).click()
        page.get_by_role("button", name="Reset to defaults").click()
        expect(note).to_be_hidden()
    elif then == "load":
        wait_ready(page)
        wait_text(page, "#numbers", core_text(defaults()))
        screenshot(page, "autosave-unreadable")
        values = {**defaults(), "seat_angle": 74.25}
        design = tmp_path / "design.sabcad.json"
        design.write_text(to_json(values), encoding="utf-8")
        load(page, design)
        wait_text(page, "#numbers", core_text(values))
        expect(note).to_be_hidden()


@pytest.mark.parametrize("payload", [
    VERSION_1_VALUES,
    {"format_version": 1, "values": VERSION_1_VALUES},
    VERSION_2_VALUES,
    {"format_version": 2, "values": VERSION_2_VALUES},
    VERSION_3_VALUES,
    {"format_version": 3, "values": VERSION_3_VALUES},
], ids=["version-1-values", "version-1-design", "version-2-values", "version-2-design",
        "version-3-values", "version-3-design"])
def test_old_autosave_dropped_with_note(page, site, payload):
    """FR-31, FR-5, FR-5a, FR-13: values autosaved before the dropout styles were added
    (version 3, without `rear_dropout` and `front_dropout`) are dropped the same way, as are
    values autosaved before the inset replaced the centre spacing at
    the BB (design format version 1, with `cs_spacing_bb`), or before the overlap, top style
    and cap angle replaced the seat stays' spacing at the top (version 2, with
    `ss_spacing_top`), whether as the form's values or as a design of that version, fail the
    format check. They are dropped with the note "Saved values were unreadable; defaults
    restored", never read with the default inset or overlap in silence: the form shows the
    defaults, which are stored, and once the engine is ready the numbers are the defaults'
    with no warning."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    page.evaluate("([key, text]) => localStorage.setItem(key, text)", [STORE, json.dumps(payload)])
    page.reload()
    expect(page.get_by_text(UNREADABLE)).to_be_visible()
    page.wait_for_selector("#inputs details")
    assert shown(page) == as_shown(defaults())
    assert stored(page) == defaults()
    wait_ready(page)
    wait_text(page, "#numbers", core_text(defaults()))
    expect(page.locator("#warnings")).to_be_attached()
    expect(page.locator("#warnings")).to_be_hidden()


# Storage that is full (setItem throws), or blocked altogether (reading localStorage
# throws, as in some private modes). Test init scripts, not part of the page.
STORAGE_FULL = """Storage.prototype.setItem = function () {
  throw new DOMException('The quota has been exceeded.', 'QuotaExceededError');
};"""
STORAGE_BLOCKED = """Object.defineProperty(window, 'localStorage', {
  configurable: true,
  get() { throw new DOMException('The operation is insecure.', 'SecurityError'); },
});"""


@pytest.mark.parametrize("script", [STORAGE_FULL, STORAGE_BLOCKED], ids=["full", "blocked"])
def test_autosave_unavailable(page, site, script):
    """FR-31: if storage is unavailable or full, a one-line note says "Autosave is off in
    this browser", and the page keeps working: typing still updates the numbers."""
    page.add_init_script(script)
    open_ready(page, site)
    expect(page.get_by_text(AUTOSAVE_OFF)).to_be_visible()
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    expect(page.get_by_text(AUTOSAVE_OFF)).to_be_visible()
    if script is STORAGE_FULL:
        screenshot(page, "autosave-off")


def test_reset_defaults(page, site):
    """FR-31: "Reset to defaults", in the top bar's menu, sets every input to its default,
    overwrites the stored values with the defaults (so a reload shows them too), and updates
    the drawing: the problems clear and the downloads are enabled again."""
    changed = {**defaults(), "seat_angle": 74.5, "head_angle": 95.0, "layout": "hellenic",
               "design_name": "Changed"}
    open_ready(page, site)
    retype(field(page, SEAT_ANGLE), "74.50")
    retype(field(page, HEAD_ANGLE), "95")
    field(page, "Layout").select_option(label="Hellenic")
    retype(field(page, DESIGN_NAME), "Changed")
    wait_text(page, "#problems", core_text(changed))
    assert stored(page) == changed
    page.get_by_text("Menu", exact=True).click()
    expect(page.get_by_role("button", name="Reset to defaults")).to_be_visible()
    screenshot(page, "menu-open")
    page.get_by_role("button", name="Reset to defaults").click()
    expect(field(page, SEAT_ANGLE)).to_have_value("73.00")
    assert shown(page) == as_shown(defaults())
    assert stored(page) == defaults()
    wait_text(page, "#numbers", core_text(defaults()))
    expect(page.locator("#problems")).to_be_hidden()
    expect_downloads(page, enabled=True)
    expect(page.get_by_role("button", name="Reset to defaults")).to_be_hidden()
    page.reload()
    page.wait_for_selector("#inputs details")
    assert shown(page) == as_shown(defaults())
