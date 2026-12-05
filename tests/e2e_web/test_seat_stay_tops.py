# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The seat stay top inputs, their drawing and their warnings on the web page (PRD FR-5a,
FR-15b, FR-28, FR-30).

Every test types real keys into the built page, or chooses from its drop-downs, as a person
would, and compares what the page shows with the core's own output for the same values.
"""

import re
import xml.etree.ElementTree as ET

import pytest
from conftest import core_text, expect_downloads, field, open_ready, retype, screenshot, wait_text
from playwright.sync_api import expect
from test_files import load
from test_form import core_seatstays_svg, dom_items, svg_items

from sabcad.design_io import to_json
from sabcad.numbers import warnings_text
from sabcad.params import defaults
from straight import straight_defaults
from sabcad.validate import check

pytestmark = pytest.mark.web

STYLE = "Seat stay top"
OVERLAP = "Seat stay overlap (mm)"
CAP_ANGLE = "Seat stay cap angle (deg)"
STALE = re.compile(r"\bstale\b")


def butted(overlap: float) -> str:
    """Warning (a), word for word as FR-5a gives it, for butted stays on the default diamond
    frame (16 mm stays on the seat tube)."""
    return (f"Warning: Butted seat stays overlap the seat tube by only {overlap:.2f} mm of "
            f"their 16.00 mm diameter: their ends are open past it (ss_overlap, ss_top_style, "
            f"seat_stay_od).")


CROSS_1_40 = "Warning: The seat stays cross by 1.40 mm at the top (ss_overlap, seat_tube_od)."


def expect_live(page, values: dict) -> None:
    """A warned frame is still drawn and downloadable (FR-30): not grayed, no problems, the
    downloads enabled, and the Seat stays tab shows the core's seat stay views for these values."""
    expect(page.locator("#drawing")).not_to_have_class(STALE)
    expect(page.locator("#problems")).to_be_hidden()
    expect_downloads(page, enabled=True)
    assert dom_items(page.locator("#view-seatstays svg")) == svg_items(core_seatstays_svg(values))


def test_butted_warnings_show_and_clear(page, site, tmp_path):
    """FR-5a, FR-30: on a design with straight stays (the default's bent seat stays pinch at an
    overlap of 15, which is refused), choosing Butted and typing 12 in the overlap shows
    warning (a) in the amber note, word for word, and the drawings stay live; the numbers are
    the core's, with "Seat stay spacing at top (mm): 20.6". Typing 15 makes the stays cross by
    1.40 mm: warnings (a) and (b) both show, in that order. Reset to defaults clears the note."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    straight = tmp_path / "straight.sabcad.json"
    straight.write_text(to_json(straight_defaults()), encoding="utf-8")
    load(page, straight)
    wait_text(page, "#numbers", core_text(straight_defaults()))
    note = page.locator("#warnings")
    expect(note).to_be_hidden()
    page.get_by_role("tab", name="Seat stays").click()

    eight = {**straight_defaults(), "ss_top_style": "butted"}
    field(page, STYLE).select_option(label="Butted")
    wait_text(page, "#numbers", core_text(eight))
    wait_text(page, "#warnings", butted(8))

    twelve = {**eight, "ss_overlap": 12.0}
    assert warnings_text(check(twelve)[0]) == butted(12)
    retype(field(page, OVERLAP), "12")
    wait_text(page, "#numbers", core_text(twelve))
    wait_text(page, "#warnings", butted(12))
    expect(note).to_be_visible()
    assert "Seat stay spacing at top (mm): 20.6" in core_text(twelve).splitlines()
    expect_live(page, twelve)
    screenshot(page, "seat-stay-top-numbers")

    fifteen = {**eight, "ss_overlap": 15.0}
    both = f"{butted(15)}\n{CROSS_1_40}"
    assert warnings_text(check(fifteen)[0]) == both
    retype(field(page, OVERLAP), "15")
    wait_text(page, "#numbers", core_text(fifteen))
    wait_text(page, "#warnings", both)
    expect(note).to_be_visible()
    assert "Seat stay spacing at top (mm): 14.6" in core_text(fifteen).splitlines()
    expect_live(page, fifteen)
    screenshot(page, "seat-stay-top-warnings")

    page.get_by_text("Menu", exact=True).click()
    page.get_by_role("button", name="Reset to defaults").click()
    expect(field(page, STYLE)).to_have_value("capped")
    expect(field(page, OVERLAP)).to_have_value("8.00")
    wait_text(page, "#numbers", core_text(defaults()))
    expect(note).to_be_hidden()
    assert note.text_content() == ""
    expect_live(page, defaults())


FAR_SIDE_50 = ("Seat stay overlap must be at most 43.6 mm, so each seat stay overlaps the seat "
               "tube it joins by at least 1 mm on the tube's far side (ss_overlap, "
               "seat_tube_od, seat_stay_od, seat_stay_taper_end, seat_stay_taper_od, "
               "seat_stay_taper_length).")


def test_floating_stays_refused(page, site):
    """FR-5, FR-28, FR-30: typing 50 in the overlap puts the stays past the seat tube's far
    side (28.6 + 16 - 50 < 1 mm), so the page shows the core's problem text, which holds the
    far-side refusal word for word, in red; the Seat stays drawing is not updated (the last valid
    one stays, grayed) and the downloads are disabled. Typing 8 again clears it."""
    open_ready(page, site)
    page.get_by_role("tab", name="Seat stays").click()
    drawn = page.locator("#view-seatstays svg")
    before = dom_items(drawn)
    fifty = {**defaults(), "ss_overlap": 50.0}
    assert FAR_SIDE_50 in core_text(fifty)

    retype(field(page, OVERLAP), "50")
    wait_text(page, "#problems", core_text(fifty))
    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#drawing")).to_have_class(STALE)
    expect_downloads(page, enabled=False)
    assert dom_items(drawn) == before, "the last valid drawing stays"
    assert page.locator("#numbers").text_content() == core_text(defaults())
    screenshot(page, "seat-stay-far-side-refused")

    retype(field(page, OVERLAP), "8")
    expect(page.locator("#problems")).to_be_hidden()
    expect_live(page, defaults())


SEAT_TEXTS = "() => [...document.querySelectorAll('#view-seatstays svg text')].map((t) => t.textContent)"
SEAT_HAS = """(label) => [...document.querySelectorAll('#view-seatstays svg text')]
  .some((t) => t.textContent === label)"""


def seat_degrees(page) -> list[str]:
    """The Seat stays tab's angle labels ("<value>°"), sorted."""
    return sorted(t for t in page.evaluate(SEAT_TEXTS) if t.endswith("°"))


def core_degrees(values: dict) -> list[str]:
    """The angle labels of the core's seat stay views for these values, sorted."""
    return sorted(e.text for e in ET.fromstring(core_seatstays_svg(values)).iter()
                  if e.tag.endswith("text") and (e.text or "").endswith("°"))


def test_cap_angle_drawn_only_when_capped(page, site):
    """FR-5a, FR-28: with capped stays, typing 30 in the cap angle draws its label, "30.0°",
    in the Seat stays tab: the core's views for those values. Choosing Butted removes that
    label, because a butted top ignores the cap angle, while the other angle labels (the
    seat stay's) stay as they were."""
    open_ready(page, site)
    page.get_by_role("tab", name="Seat stays").click()
    capped = {**defaults(), "ss_cap_angle": 30.0}
    butted_30 = {**capped, "ss_top_style": "butted"}
    assert "30.0°" in core_degrees(capped) and "30.0°" not in core_degrees(butted_30)

    retype(field(page, CAP_ANGLE), "30")
    page.wait_for_function(SEAT_HAS, arg="30.0°")
    assert dom_items(page.locator("#view-seatstays svg")) == svg_items(core_seatstays_svg(capped))
    shown = seat_degrees(page)
    assert shown == core_degrees(capped)

    field(page, STYLE).select_option(label="Butted")
    wait_text(page, "#warnings", butted(8))
    page.wait_for_function(f"(label) => !({SEAT_HAS})(label)", arg="30.0°")
    assert dom_items(page.locator("#view-seatstays svg")) == svg_items(core_seatstays_svg(butted_30))
    remaining = seat_degrees(page)
    assert remaining == core_degrees(butted_30)
    assert remaining and remaining == [d for d in shown if d != "30.0°"]


def test_seat_stay_top_inputs(page, site):
    """FR-5a, FR-15b, FR-30: the Rear triangle group holds the three inputs: the overlap
    (8.00), the top style (a choice, Capped, Butted or Wrap-around, Capped chosen) and the cap angle
    (0.00). The overlap's and the cap angle's tooltips give the range, then the hint on its
    own line."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(site)
    page.wait_for_selector("#inputs details")
    group = page.locator("#group-rear-triangle")
    overlap, style, angle = (field(page, label) for label in (OVERLAP, STYLE, CAP_ANGLE))
    for f in (overlap, style, angle):
        expect(group.locator(f"#{f.get_attribute('id')}")).to_have_count(1)
    expect(overlap).to_have_value("8.00")
    expect(overlap).to_have_attribute(
        "title", "1 to 60 mm, in steps of 0.01\n"
                 "sideways overlap of each stay on the tube it joins")
    expect(style).to_have_value("capped")
    assert style.evaluate("(s) => [...s.options].map((o) => [o.value, o.text])") == [
        ["capped", "Capped"], ["butted", "Butted"], ["wraparound", "Wrap-around"]]
    expect(angle).to_have_value("0.00")
    expect(angle).to_have_attribute(
        "title", "-30 to 60 deg, in steps of 0.01\n"
                 "0 = square to the stay; + tilts toward level; ignored when butted")
    style.scroll_into_view_if_needed()
    screenshot(page, "seat-stay-top-inputs")
