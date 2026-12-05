# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The stay note under the Side, Chainstays and Seat stays drawings (PRD FR-28, FR-30).

The page says, in one plain line under the drawing, that the stays are drawn centre to centre
to the axle. It shows on the Side, Chainstays and Seat stays tabs, not on the 3D tab, with every dropout style.
Every test clicks and types in the built page, as a person would.
"""

import re

import pytest
from conftest import core_text, field, open_ready, retype, screenshot, wait_text
from playwright.sync_api import expect
from test_files import load

from sabcad.design_io import to_json
from sabcad.params import defaults

pytestmark = pytest.mark.web

DRAWING_TABS = ("#tab-side", "#tab-chainstays", "#tab-seatstays")
NOTE = ("Stays are drawn centre to centre to the axle; cut them to fit the dropout "
        "(see the dropout view).")
INSET = "Chainstay inset at BB shell face (mm)"
OVERHANG = {**defaults(), "cs_inset_bb": -3.27}
BOX = "(e) => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom}; }"
COLOUR = "(e) => getComputedStyle(e).color"


def test_stay_note_text(page, site):
    """FR-28: the note reads exactly the web text on the Side, Chainstays and Seat stays tabs, and is not
    shown on the 3D tab; going back shows it again."""
    open_ready(page, site)
    note = page.locator("#stay-note")
    for tab in DRAWING_TABS:
        page.click(tab)
        expect(note).to_be_visible()
        assert note.text_content() == NOTE
        screenshot(page, f"stay-note-{tab[5:]}")
    page.click("#tab-3d")
    expect(note).to_be_hidden()
    screenshot(page, "stay-note-3d")
    page.click("#tab-side")
    expect(note).to_be_visible()


def test_stay_note_under_drawing(page, site):
    """FR-28: the note sits directly under the drawing, after #views and before #warnings,
    also with a warning showing and with the guide open; its colour is not the warnings'."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    note, views, warnings = (page.locator(s) for s in ("#stay-note", "#views", "#warnings"))
    retype(field(page, INSET), "-3.27")
    wait_text(page, "#numbers", core_text(OVERHANG))
    expect(warnings).to_be_visible()
    assert page.evaluate(
        "() => document.getElementById('views').nextElementSibling.id") == "stay-note"
    for tab in DRAWING_TABS:
        page.click(tab)
        for guide_open in (False, True):
            if guide_open:
                page.click("#open-guide")
                expect(page.locator("#guide")).to_be_visible()
            n, v, w = (e.evaluate(BOX) for e in (note, views, warnings))
            assert n["top"] >= v["bottom"]
            assert n["bottom"] <= w["top"]
            assert note.evaluate(COLOUR) != warnings.evaluate(COLOUR)
        if tab == "#tab-side":
            screenshot(page, "stay-note-warnings")
        page.click("#close-guide")


def test_stay_note_with_plate_dropout(page, site):
    """FR-28: the note shows with the plate dropout style too."""
    open_ready(page, site)
    before = page.locator("#drawing").get_attribute("data-update-id")
    page.locator('#inputs [name="rear_dropout"]').select_option("plate")
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    expect(page.locator("#stay-note")).to_be_visible()
    assert page.locator("#stay-note").text_content() == NOTE


def test_labels_clear_with_note(page, site):
    """FR-28: at 1280 x 720 the note keeps the whole-drawing view readable: the drawing
    pane stays tall, and the note is on screen below it (test_labels.py checks the labels
    themselves at this size)."""
    page.set_viewport_size({"width": 1280, "height": 720})
    open_ready(page, site)
    views = page.locator("#views").bounding_box()
    note = page.locator("#stay-note").bounding_box()
    assert views["height"] >= 300
    assert note["y"] >= views["y"] + views["height"]
    screenshot(page, "stay-note-720")


def test_stay_note_after_load_and_while_invalid(page, site, tmp_path):
    """FR-28: the note is page text, not part of the drawing. After a design file loads it
    shows on Side, Chainstays and Seat stays with the same text; while the input is invalid (the drawing is
    greyed, its problems showing) it stays visible and unchanged."""
    values = {**defaults(), "head_angle": 71.0}
    design = tmp_path / "loaded.sabcad.json"
    design.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    load(page, design)
    wait_text(page, "#numbers", core_text(values))
    note = page.locator("#stay-note")
    for tab in DRAWING_TABS:
        page.click(tab)
        expect(note).to_be_visible()
        assert note.text_content() == NOTE
    retype(field(page, "Head tube angle (deg)"), "95")
    wait_text(page, "#problems", core_text({**values, "head_angle": 95.0}))
    expect(page.locator("#drawing")).to_have_class(re.compile(r"\bstale\b"))
    for tab in DRAWING_TABS:
        page.click(tab)
        expect(note).to_be_visible()
        assert note.text_content() == NOTE
        assert note.evaluate("(e) => getComputedStyle(e).opacity") == "1"


@pytest.mark.parametrize("size", [(1280, 800), (390, 844)], ids=["guide-1280", "phone-390"])
def test_reset_view_label_on_one_line(page, site, size):
    """FR-28: "Reset view" stays on one line, with the guide open at 1280 x 800 and at phone
    width; the hint wraps instead. One line means the button is no taller than a tab."""
    page.set_viewport_size({"width": size[0], "height": size[1]})
    open_ready(page, site)
    page.click("#open-guide")
    expect(page.locator("#guide")).to_be_visible()
    reset = page.locator("#reset-view").bounding_box()
    tab = page.locator("#tab-side").bounding_box()
    assert reset["height"] <= tab["height"] + 2, (reset, tab)
    screenshot(page, f"reset-view-{size[0]}")
    page.click("#close-guide")  # the guide covers the page on a phone; look at the bar too
    expect(page.locator("#guide")).to_be_hidden()
    assert page.locator("#reset-view").bounding_box()["height"] <= tab["height"] + 2
    screenshot(page, f"reset-view-{size[0]}-closed")
