# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The Curves section of the input panel (PRD FR-33, with FR-15b, FR-13 and FR-31).

It is closed on load; its fields are a grid of one row per tube and bend point (name,
position, offset, plane, radius) whose inputs keep their ids and full labels; on a phone each
row's fields stack under its name. Typing in it changes the drawing and the 3D model. A format-5
design file or autosave (no bend keys) and a format-4 one load straight and are written as
format 8, each equal to the core's migration (Review Focus 5).
"""

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

from conftest import core_text, download, field, open_ready, retype, wait_ready, wait_text
from playwright.sync_api import expect
from test_3d import VIEW, open_3d, wait_model
from test_files import load, shown
from test_form import core_side_svg, dom_items, svg_items
from straight import STRAIGHT_CURVES as FROZEN_CURVES

from sabcad import design_io
from sabcad.design_io import from_json, to_json
from sabcad.params import PARAMS, defaults

pytestmark = pytest.mark.web

TUBES = ("chainstay", "seat_stay", "fork_blade")
ROW_KEYS = [(t, k) for t in TUBES for k in (1, 2)]
PARTS = ("pos", "offset", "plane", "radius")
BY_NAME = {p.name: p for p in PARAMS}
CURVE_KEYS = [p.name for p in PARAMS if p.group == "Curves"]
GROUPS = "#inputs details.group"
ROWS = "#group-curves .curve-row"
SIDE = "#view-side svg"
OPEN = "#group-curves > summary"
BLADE_BEND = {"fork_blade_bend1_offset": 12.0}  # a bend in the side plane (the default plane)
# A second blade bend, which the default design does not have: its 3D model gains arcs.
BLADE_BEND_2 = {"fork_blade_bend2_pos": 300.0, "fork_blade_bend2_offset": 12.0}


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


def test_curves_closed_on_load(page, site):
    """FR-33: the Curves group is the last group and starts closed, as Tapers does; every
    other group is open. Opening it shows its fields."""
    open_ready(page, site)
    groups = page.locator(GROUPS).evaluate_all("(g) => g.map((d) => [d.dataset.group, d.open])")
    assert groups[-2:] == [["Tapers", False], ["Curves", False]]
    assert len(groups) > 2 and all(is_open for _, is_open in groups[:-2])
    expect(page.locator(ROWS).first).to_be_hidden()
    page.locator(OPEN).click()
    expect(page.locator(ROWS).first).to_be_visible()


def test_curves_grid_rows(page, site):
    """FR-33, FR-15b: six rows (chainstay, seat stay, fork blade, each bend 1 then 2), each
    with a name and four inputs (position, offset, plane, radius) whose accessible names are
    the full labels and whose ids are param-<name>; the column headers carry the units and the
    number inputs keep their range tooltip."""
    open_ready(page, site)
    page.locator(OPEN).click()
    rows = page.locator(ROWS)
    assert rows.count() == 6
    for row, (tube, k) in zip(rows.all(), ROW_KEYS):
        names = [f"{tube}_bend{k}_{part}" for part in PARTS]
        ids = row.locator("select, input").evaluate_all("(e) => e.map((x) => x.id)")
        assert ids == [f"param-{n}" for n in names]
        for name in names:
            assert field(page, BY_NAME[name].label).get_attribute("id") == f"param-{name}"
        assert row.locator(".curve-name").text_content() == (
            BY_NAME[names[0]].label.removesuffix(" position"))
    assert [r.locator(".curve-name").text_content() for r in rows.all()] == [
        f"{t.replace('_', ' ').capitalize()} bend {k}" for t, k in ROW_KEYS]
    heads = page.locator("#group-curves .curve-heads").inner_text().lower()
    for text in ("position (mm)", "offset (mm)", "plane (deg)", "radius (mm)"):
        assert text in heads
    pos = BY_NAME["chainstay_bend1_pos"]
    assert page.locator("#param-chainstay_bend1_pos").get_attribute("title") == (
        f"{pos.minimum:g} to {pos.maximum:g} {pos.unit}, in steps of {pos.step:g}")


NUMBER_FIT_JS = """(widest) => [...document.querySelectorAll('#group-curves input')].map((e) => {
  const was = e.value;
  e.value = widest[e.name];   // the widest text the field can show: a bound of its range
  const fits = e.scrollWidth <= e.clientWidth;
  e.value = was;
  return [e.name, fits, e.getBoundingClientRect().width];
})"""


@pytest.mark.parametrize("context_options",
                         [{"viewport": {"width": w, "height": h}}
                          for w, h in [(1280, 800), (900, 700), (390, 844), (320, 640)]],
                         ids=["1280x800", "900x700", "390x844", "320x640"])
def test_curves_numbers_fit_when_open(page, site, context_options):
    """FR-33: measured with the group OPEN (a closed one lays out at zero width), every
    number input shows its widest text in full and neither the inputs pane nor the page
    scrolls sideways."""
    open_ready(page, site)
    page.locator(OPEN).click()
    expect(page.locator(ROWS).first).to_be_visible()
    widest = {n: max((f"{BY_NAME[n].minimum:.2f}", f"{BY_NAME[n].maximum:.2f}"), key=len)
              for n in CURVE_KEYS}
    got = page.evaluate(NUMBER_FIT_JS, widest)
    assert len(got) == 24
    assert [n for n, fits, width in got if not fits or width < 30] == []
    assert page.locator("#inputs").evaluate("(e) => e.scrollWidth <= e.clientWidth")
    assert page.evaluate("() => document.scrollingElement.scrollWidth "
                         "<= document.scrollingElement.clientWidth")


@pytest.mark.webgl
def test_editing_a_bend_changes_drawing_and_3d(page, site):
    """FR-28, FR-29: giving the fork blade a second bend (position 300, offset 12) changes the
    Side drawing (it is the core's for those values) and the 3D model (a new model of that
    update, with more triangles)."""
    open_ready(page, site)
    before = side(page)
    assert before == svg_items(core_side_svg(defaults()))
    open_3d(page)
    wait_model(page)
    triangles = int(page.locator(VIEW).get_attribute("data-triangles"))
    page.locator(OPEN).click()
    retype(field(page, BY_NAME["fork_blade_bend2_pos"].label), "300")
    retype(field(page, BY_NAME["fork_blade_bend2_offset"].label), "12")
    values = {**defaults(), **BLADE_BEND_2}
    wait_text(page, "#numbers", core_text(values))
    after = side_is(page, values)
    assert after != before
    wait_model(page)
    assert int(page.locator(VIEW).get_attribute("data-triangles")) > triangles


def test_phone_layout_stacks(page, site):
    """FR-33: at 390 x 844 each row's fields stack under its name and no input is wider
    than the panel; the column headers are hidden."""
    page.set_viewport_size({"width": 390, "height": 844})
    open_ready(page, site)
    page.locator(OPEN).click()
    panel = page.locator("#inputs").bounding_box()
    assert page.locator("#inputs").evaluate("(e) => e.scrollWidth <= e.clientWidth")
    assert page.locator(ROWS).count() == 6
    for row in page.locator(ROWS).all():
        name = row.locator(".curve-name").bounding_box()
        bottom = name["y"] + name["height"]
        for control in row.locator("select, input").all():
            box = control.bounding_box()
            assert box["x"] >= panel["x"] - 1
            assert box["x"] + box["width"] <= panel["x"] + panel["width"] + 1
            assert box["y"] >= bottom - 1, "fields stack under the name"
            bottom = box["y"] + box["height"]
    expect(page.locator("#group-curves .curve-heads")).to_be_hidden()


def test_invalid_bend_while_closed_shows_problem_only(page, site):
    """FR-5, FR-33: with Curves closed, a bend 1 position under 20 mm of the chord's end
    shows the core's refusal text in the problems area; nothing opens the group."""
    open_ready(page, site)
    values = {**defaults(), "chainstay_bend1_offset": 10.0, "chainstay_bend1_pos": 21.0}
    expected = core_text(values)
    assert expected != core_text(defaults())
    for name in ("chainstay_bend1_offset", "chainstay_bend1_pos"):
        page.locator(f"#param-{name}").evaluate(
            "(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); }",
            str(values[name]))
    wait_text(page, "#problems", expected)
    assert page.locator("#group-curves").evaluate("(d) => d.open") is False
    expect(page.locator(ROWS).first).to_be_hidden()


# --- formats 7 and older: files and autosaves ----------------------------------------------------------

def _old_values(version: int, **changed) -> dict:
    """The form's values as a file or autosave of `version` held them: none has the tire width
    (format 8); before 7 no wrap join radius; before 6 no bend keys; for version 4 no taper keys
    either."""
    values = {**defaults(), **changed}
    drop = {7: (), 6: ("ss_wrap_radius",), 5: ("_bend", "ss_wrap_radius"),
            4: ("_bend", "_taper_", "ss_wrap_radius")}[version] + ("rear_tire_width",)
    return {k: v for k, v in values.items() if not any(d in k for d in drop)}


def _core(version: int, values: dict) -> dict:
    return from_json(json.dumps({"format_version": version, "values": values}))


def _as_shown(values: dict) -> dict:
    return {k: f"{v:.2f}" if isinstance(v, float) else v for k, v in values.items()}


def _seed(page, site, values: dict) -> None:
    page.goto(site)
    page.wait_for_selector("#inputs details")
    page.evaluate("([key, text]) => localStorage.setItem(key, text)",
                  ["sabcad.values", json.dumps(values)])
    page.reload()
    page.wait_for_selector("#inputs details")


def test_v5_file_round_trip(page, site, tmp_path):
    """FR-13, FR-30, Review Focus 5: a format-5 file loads straight, saves as format 8, equal
    to the core's migration, and loading the saved file gives the same drawing."""
    old = _old_values(5)
    migrated = _core(5, old)
    assert {k: migrated[k] for k in CURVE_KEYS} == FROZEN_CURVES  # not today's defaults
    path = tmp_path / "v5.sabcad.json"
    path.write_text(json.dumps({"format_version": 5, "values": old}), encoding="utf-8")
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    first = side_is(page, migrated)
    saved = Path(download(page, "Save JSON").path())
    text = saved.read_text(encoding="utf-8")
    assert json.loads(text)["format_version"] == 8
    assert text == to_json(migrated)
    page.goto(site)
    wait_text(page, "#numbers", core_text(migrated))
    load(page, saved)
    wait_text(page, "#numbers", core_text(migrated))
    assert side_is(page, migrated) == first


def test_v6_file_saves_as_format_8(page, site, tmp_path):
    """FR-13: a format-6 file (no wrap join radius) loads, gets the radius at its default, and
    is saved as format 8, equal to the core's migration."""
    old = _old_values(6, seat_stay_od=15.0)
    migrated = _core(6, old)
    assert migrated["ss_wrap_radius"] == BY_NAME["ss_wrap_radius"].default == 30
    path = tmp_path / "v6.sabcad.json"
    path.write_text(json.dumps({"format_version": 6, "values": old}), encoding="utf-8")
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    saved = Path(download(page, "Save JSON").path())
    assert saved.read_text(encoding="utf-8") == to_json(migrated)


def test_v7_file_gets_a_25_mm_tire_and_saves_as_format_8(page, site, tmp_path):
    """FR-13: a format-7 file loads with the tire at 25 mm, whatever the default is, draws it so,
    and is saved as format 8, equal to the core's migration."""
    old = _old_values(7, seat_stay_od=15.0)
    migrated = _core(7, old)
    assert migrated["rear_tire_width"] == 25.0 != BY_NAME["rear_tire_width"].default
    path = tmp_path / "v7.sabcad.json"
    path.write_text(json.dumps({"format_version": 7, "values": old}), encoding="utf-8")
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    side_is(page, migrated)
    assert field(page, "Rear tire width (mm)").input_value() == "25.00"
    saved = Path(download(page, "Save JSON").path())
    assert saved.read_text(encoding="utf-8") == to_json(migrated)


def test_v4_file_saves_as_format_8(page, site, tmp_path):
    """FR-13: a format-4 file passes through every migration and is saved as format 8."""
    old = _old_values(4, chainstay_od=23.5)
    migrated = _core(4, old)
    path = tmp_path / "v4.sabcad.json"
    path.write_text(json.dumps({"format_version": 4, "values": old}), encoding="utf-8")
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(migrated))
    saved = Path(download(page, "Save JSON").path())
    assert json.loads(saved.read_text(encoding="utf-8"))["format_version"] == 8
    assert saved.read_text(encoding="utf-8") == to_json(migrated)


@pytest.mark.parametrize("version", [7, 6, 5, 4])
def test_old_autosave_is_upgraded(page, site, version):
    """FR-31, FR-13, Review Focus 5: values autosaved before the tire width (format 7), before
    the wrap radius (format 6), before curves (format 5) or before tapers (format 4) are
    restored, not dropped: no "unreadable" note, the tire 25 mm wide (not today's 60), and the
    form's values and the stored ones equal the core's migration of the same values."""
    old = _old_values(version, chainstay_od=23.5, seat_stay_od=15.0)
    migrated = _core(version, old)
    assert migrated["rear_tire_width"] == 25.0
    if version <= 5:  # the frozen format-6 values, not today's defaults
        assert {k: migrated[k] for k in CURVE_KEYS} == FROZEN_CURVES
    else:  # a format-6 set carries its own bend values
        assert {k: migrated[k] for k in CURVE_KEYS} == {k: old[k] for k in CURVE_KEYS}
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_hidden()
    assert shown(page) == _as_shown(migrated)
    assert json.loads(page.evaluate("() => localStorage.getItem('sabcad.values')")) == migrated
    wait_ready(page)
    wait_text(page, "#numbers", core_text(migrated))
    side_is(page, migrated)


def test_old_autosave_with_typed_text_is_upgraded_as_the_core_migrates(page, site):
    """FR-31, FR-13: a format-4 autosave whose chainstay outside diameter is typed text
    ("23.5x") is restored, not dropped: the outside diameter and the taper end diameter boxes
    both show "23.5x", and the form's values and the stored ones equal the core's migration
    of the same values (the migrations: the end diameter is the stored outside diameter, as
    stored; `from_json` then refuses the file, which the page does by its checks)."""
    old = _old_values(4, chainstay_od="23.5x")
    migrated = design_io._migrate_v7(design_io._migrate_v6(design_io._migrate_v5(
        design_io._migrate_v4(old))))
    assert migrated["chainstay_od"] == migrated["chainstay_taper_od"] == "23.5x"
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_hidden()
    now = shown(page)
    assert now["chainstay_od"] == now["chainstay_taper_od"] == "23.5x"
    assert now == _as_shown(migrated)
    assert json.loads(page.evaluate("() => localStorage.getItem('sabcad.values')")) == migrated


@pytest.mark.parametrize("version", [7, 6, 5, 4])
def test_old_autosave_with_a_missing_key_is_dropped(page, site, version):
    """FR-31: only the exact old sets are upgraded: one with another key missing is dropped
    with the note, and the defaults are shown."""
    old = _old_values(version)
    del old["bb_drop"]
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_visible()
    assert shown(page) == _as_shown(defaults())


def test_half_upgraded_autosave_is_dropped(page, site):
    """FR-31: a set with the tapers but only some bend keys is not an old format: dropped."""
    old = _old_values(5)
    old[CURVE_KEYS[0]] = BY_NAME[CURVE_KEYS[0]].default
    _seed(page, site, old)
    expect(page.get_by_text("Saved values were unreadable")).to_be_visible()
