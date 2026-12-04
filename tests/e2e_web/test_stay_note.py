# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The stay note under the Side and Rear drawings (PRD FR-28, FR-30).

The page says, in one plain line under the drawing, that the stays are drawn centre to centre
to the axle. It shows on the Side and Rear tabs, not on the 3D tab, with every dropout style.
Every test clicks and types in the built page, as a person would.
"""

import pytest
from conftest import core_text, field, open_ready, retype, screenshot, wait_text
from playwright.sync_api import expect

from sabcad.params import defaults

pytestmark = pytest.mark.web

NOTE = ("Stays are drawn centre to centre to the axle; cut them to fit the dropout "
        "(see the dropout view).")
INSET = "Chainstay inset at BB shell face (mm)"
OVERHANG = {**defaults(), "cs_inset_bb": -3.27}
BOX = "(e) => { const r = e.getBoundingClientRect(); return {top: r.top, bottom: r.bottom}; }"
COLOUR = "(e) => getComputedStyle(e).color"


def test_stay_note_text(page, site):
    """FR-28: the note reads exactly the web text on the Side and the Rear tab, and is not
    shown on the 3D tab; going back shows it again."""
    open_ready(page, site)
    note = page.locator("#stay-note")
    for tab in ("#tab-side", "#tab-rear"):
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
    for tab in ("#tab-side", "#tab-rear"):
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
