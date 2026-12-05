# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The Tapers section of the input panel (PRD FR-33, with FR-15b and FR-13).

It is closed on load; its fields are a grid of one row per tube (name, tapered end, end
diameter, taper length) whose inputs keep their ids and their full labels; on a phone each
tube's fields stack under its name. Typing in it updates the drawing like any other input,
and a version-4 design file loaded and saved again is written as version 7.
"""

import json
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

from conftest import (core_text, download, field, open_ready, retype, wait_ready,
                      wait_text)
from playwright.sync_api import expect
from test_files import load, shown
from test_form import core_side_svg, dom_items, svg_items

from sabcad.design_io import from_json, to_json
from sabcad.params import PARAMS, defaults
from straight import STRAIGHT_CURVES

pytestmark = pytest.mark.web

TUBES = ("top_tube", "down_tube", "seat_tube", "chainstay", "seat_stay", "fork_blade",
         "steerer", "head_tube")
BY_NAME = {p.name: p for p in PARAMS}
GROUPS = "#inputs details.group"
ROWS = "#group-tapers .taper-row"
SIDE = "#view-side svg"


def side(page) -> list:
    return dom_items(page.locator(SIDE))


def side_is(page, values: dict) -> list:
    """Wait (up to 30 s) until the Side drawing is the core's for `values`; return it."""
    expected = svg_items(core_side_svg(values))
    deadline = time.monotonic() + 30
    while (got := side(page)) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(200)
    assert got == expected
    return got


def test_tapers_closed_on_load(page, site):
    """FR-33: the Tapers group (the one before Curves) starts closed; every other group but
    Curves is open. Opening it shows its fields."""
    open_ready(page, site)
    groups = page.locator(GROUPS).evaluate_all("(g) => g.map((d) => [d.dataset.group, d.open])")
    assert groups[-2] == ["Tapers", False]
    assert len(groups) > 2 and all(is_open for _, is_open in groups[:-2])
    expect(page.locator(ROWS).first).to_be_hidden()
    page.locator("#group-tapers > summary").click()
    expect(page.locator(ROWS).first).to_be_visible()


def test_tapers_grid_rows(page, site):
    """FR-33, FR-15b: eight rows in the order top tube ... head tube, each with a name and
    three inputs (tapered end, end diameter, taper length) whose accessible names are the
    full labels and whose ids are param-<name>; the grid has column headers, and the number
    inputs keep their range tooltip."""
    open_ready(page, site)
    page.locator("#group-tapers > summary").click()
    rows = page.locator(ROWS)
    assert rows.count() == 8
    for row, tube in zip(rows.all(), TUBES):
        names = [f"{tube}_taper_end", f"{tube}_taper_od", f"{tube}_taper_length"]
        ids = row.locator("select, input").evaluate_all("(e) => e.map((x) => x.id)")
        assert ids == [f"param-{n}" for n in names]
        for name in names:
            label = BY_NAME[name].label
            assert field(page, label).get_attribute("id") == f"param-{name}"
        tube_name = BY_NAME[names[0]].label.removesuffix(" tapered end")
        assert row.locator(".taper-name").text_content() == tube_name
    heads = page.locator("#group-tapers .taper-heads").inner_text().lower()
    for text in ("tapered end", "end ø (mm)", "taper length (mm)"):
        assert text in heads
    od = BY_NAME["seat_stay_taper_od"]
    assert page.locator("#param-seat_stay_taper_od").get_attribute("title") == (
        f"{od.minimum:g} to {od.maximum:g} {od.unit}, in steps of {od.step:g}")


def test_editing_taper_updates_drawing(page, site):
    """FR-28: a taper length of 0 makes the seat stay straight: the Side drawing is the
    core's for those values and has fewer outline lines than the tapered default."""
    open_ready(page, site)
    before = side(page)
    assert before == svg_items(core_side_svg(defaults()))
    page.locator("#group-tapers > summary").click()
    retype(field(page, BY_NAME["seat_stay_taper_length"].label), "0")
    values = {**defaults(), "seat_stay_taper_length": 0.0}
    wait_text(page, "#numbers", core_text(values))
    page.wait_for_function(
        "(n) => document.querySelectorAll('#view-side svg *').length < n", arg=len(before))
    after = side_is(page, values)
    assert len(after) < len(before)


def test_phone_layout_stacks(page, site):
    """FR-33: at 390 x 844 each tube's fields stack under its name and no input is wider
    than the panel."""
    page.set_viewport_size({"width": 390, "height": 844})
    open_ready(page, site)
    page.locator("#group-tapers > summary").click()
    panel = page.locator("#inputs").bounding_box()
    assert page.locator("#inputs").evaluate("(e) => e.scrollWidth <= e.clientWidth")
    assert page.locator(ROWS).count() == 8
    for row in page.locator(ROWS).all():
        name = row.locator(".taper-name").bounding_box()
        bottom = name["y"] + name["height"]
        for control in row.locator("select, input").all():
            box = control.bounding_box()
            assert box["x"] >= panel["x"] - 1
            assert box["x"] + box["width"] <= panel["x"] + panel["width"] + 1
            assert box["y"] >= bottom - 1, "fields stack under the name"
            bottom = box["y"] + box["height"]
    expect(page.locator("#group-tapers .taper-heads")).to_be_hidden()


def _v4_file(tmp_path):
    """A version-4 file, the defaults without taper or bend keys, as format 4 wrote them, and the
    values it migrates to: every taper straight."""
    values = {k: v for k, v in defaults().items()
              if "_taper_" not in k and "_bend" not in k
              and k not in ("ss_wrap_radius", "rear_tyre_width")}
    path = tmp_path / "old.sabcad.json"
    path.write_text(json.dumps({"format_version": 4, "values": values}), encoding="utf-8")
    # the format-6 bend values and the format-8 tyre, not today's
    migrated = {**defaults(), **STRAIGHT_CURVES, "rear_tyre_width": 25.0}
    for tube in TUBES:
        migrated[f"{tube}_taper_length"] = 0.0
        migrated[f"{tube}_taper_od"] = defaults()[f"{tube}_od"]
    return path, migrated


def test_v4_file_round_trip(page, site, tmp_path):
    """FR-13, FR-30: a version-4 file loads straight, saves as format 8, and loading the
    saved file gives the same drawing."""
    path, migrated = _v4_file(tmp_path)
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    page.wait_for_function(
        "() => document.getElementById('param-seat_stay_taper_length').value === '0.00'")
    first = side_is(page, migrated)
    saved = Path(download(page, "Save JSON").path())
    text = saved.read_text(encoding="utf-8")
    assert json.loads(text)["format_version"] == 8
    assert text == to_json(migrated)
    page.goto(site)
    wait_text(page, "#numbers", core_text(migrated))
    load(page, saved)
    wait_text(page, "#numbers", core_text(migrated))
    assert shown(page)["seat_stay_taper_length"] == "0.00"
    side_is(page, migrated)


def test_invalid_taper_while_closed_shows_problem_only(page, site):
    """FR-5, FR-28, FR-33: with Tapers closed, a taper length longer than the stay shows the
    core's refusal text in the problems area and greys the drawing. The input cannot be typed
    into while closed, so the value arrives as an input event, as an autosaved one would.
    Nothing opens the group, and the page raises no error (the harness fails on any)."""
    open_ready(page, site)
    expected = core_text({**defaults(), "seat_stay_taper_length": 2000.0})
    assert "longer than the seat stay" in expected
    page.locator("#param-seat_stay_taper_length").evaluate(
        "(e) => { e.value = '2000'; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    wait_text(page, "#problems", expected)
    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#drawing")).to_have_class(re.compile(r"\bstale\b"))
    assert page.locator("#group-tapers").evaluate("(d) => d.open") is False
    expect(page.locator(ROWS).first).to_be_hidden()


def _v4_autosave(**changed) -> dict:
    """What autosave stored before tapers: the form's values without the taper keys."""
    values = {**defaults(), **changed}
    return {k: v for k, v in values.items()
            if "_taper_" not in k and "_bend" not in k
            and k not in ("ss_wrap_radius", "rear_tyre_width")}


def _as_shown(values: dict) -> dict:
    return {k: f"{v:.2f}" if isinstance(v, float) else v for k, v in values.items()}


def _seed(page, site, values: dict) -> None:
    page.goto(site)
    page.wait_for_selector("#inputs details")
    page.evaluate("([key, text]) => localStorage.setItem(key, text)",
                  ["sabcad.values", json.dumps(values)])
    page.reload()
    page.wait_for_selector("#inputs details")


def _core_migrated(values: dict) -> dict:
    return from_json(json.dumps({"format_version": 4, "values": values}))


def test_v4_autosave_is_upgraded(page, site):
    """FR-31, FR-13: values autosaved before tapers (no taper keys, a non-default chainstay
    outside diameter) are restored, not dropped: no "unreadable" note, every taper straight
    (end diameter = the stored outside diameter, length 0, the default end), and the form's
    values and the stored ones equal the core's migration of the same values."""
    old = _v4_autosave(chainstay_od=23.5, seat_stay_od=15.0)
    migrated = _core_migrated(old)
    assert migrated["chainstay_taper_od"] == 23.5 and migrated["chainstay_taper_length"] == 0
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_hidden()
    assert shown(page) == _as_shown(migrated)
    assert json.loads(page.evaluate("() => localStorage.getItem('sabcad.values')")) == migrated
    wait_ready(page)
    wait_text(page, "#numbers", core_text(migrated))
    side_is(page, migrated)


def test_v4_autosave_drawing_equals_v4_file(page, site, tmp_path):
    """FR-31: the drawing from upgraded autosaved values is the one from the same design
    loaded as a version-4 file."""
    old = _v4_autosave(chainstay_od=23.5)
    migrated = _core_migrated(old)
    _seed(page, site, old)
    wait_ready(page)
    wait_text(page, "#numbers", core_text(migrated))
    from_autosave = side_is(page, migrated)
    path = tmp_path / "old.sabcad.json"
    path.write_text(json.dumps({"format_version": 4, "values": old}), encoding="utf-8")
    page.evaluate("() => localStorage.clear()")
    page.goto(site)
    wait_ready(page)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    assert side_is(page, migrated) == from_autosave


def test_v4_autosave_with_a_missing_key_is_dropped(page, site):
    """FR-31: only the exact format-4 set is upgraded: one with another key missing is
    dropped with the note, and the defaults are shown."""
    old = _v4_autosave()
    del old["bb_drop"]
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_visible()
    assert shown(page) == _as_shown(defaults())
