# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The rear tire in the panel and the drawings (PRD 5.2, FR-19, FR-19a, FR-28, FR-31).

The tests type into the built page, as a person would, and compare what the page draws with the
core's drawing for the same values."""

import time

import pytest
from conftest import open_ready, retype, screenshot, field
from playwright.sync_api import expect
from test_form import core_tab_svg, dom_items, svg_items

from sabcad.params import defaults

pytestmark = pytest.mark.web

TIRE = "Rear tire width (mm)"
TABS = {"side": "Side", "chainstays": "Chainstays"}


def drawing_is(page, values: dict, tab: str) -> list:
    """Open `tab`; wait (up to 30 s) until its drawing is the core's for `values`."""
    page.get_by_role("tab", name=TABS[tab]).click()
    svg = page.locator(f"#view-{tab} svg")
    expected = svg_items(core_tab_svg(values, tab))
    deadline = time.monotonic() + 30
    while (got := dom_items(svg)) != expected and time.monotonic() < deadline:
        page.wait_for_timeout(200)
    assert got == expected
    return got


def tire_elements(page, tab: str) -> dict:
    """How many tire arcs (RefTire) and sections (RefTireSection) the tab draws."""
    return page.locator(f"#view-{tab} svg").evaluate("""(svg) => ({
      arcs: svg.querySelectorAll('[data-tag="RefTire"] polyline').length,
      sections: svg.querySelectorAll('[data-tag="RefTireSection"] circle').length})""")


def test_the_panel_shows_the_tire_width(page, site):
    """5.2: the Rear triangle group has "Rear tire width", 60.00 by default, after the rear
    dropout style, with its range in the tooltip."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(site)
    page.wait_for_selector("#inputs details")
    names = page.locator("#group-rear-triangle").evaluate(
        "(g) => [...g.querySelectorAll('input, select')].map((e) => e.name)")
    assert names[names.index("rear_dropout") + 1] == "rear_tire_width"
    width = field(page, TIRE)
    expect(width).to_be_visible()
    expect(width).to_have_value("60.00")
    expect(width).to_have_attribute("title", "20 to 130 mm, in steps of 0.01")


@pytest.mark.parametrize("typed", ["130", "20"])
def test_changing_the_width_redraws_the_side_and_chainstays_tabs(page, site, typed):
    """FR-19, FR-19a, FR-28: the Side tab (arcs and the seat stay section) and the Chainstays
    tab (the chainstay section) show the tire at the default, and after typing a width equal the
    core's drawing for it, with the section circle's radius half the width."""
    open_ready(page, site)
    shown = tire_elements(page, "side")  # the arcs, each in the pieces the labels leave
    assert shown["arcs"] >= 2 and shown["sections"] == 1
    drawing_is(page, defaults(), "side")
    drawing_is(page, defaults(), "chainstays")
    assert tire_elements(page, "chainstays") == {"arcs": 0, "sections": 1}
    values = {**defaults(), "rear_tire_width": float(typed)}
    retype(field(page, TIRE), typed)
    drawing_is(page, values, "side")
    drawing_is(page, values, "chainstays")
    radii = page.locator('#view-chainstays [data-tag="RefTireSection"] circle').evaluate_all(
        "(c) => c.map((e) => Number(e.getAttribute('r')))")
    assert radii == [pytest.approx(float(typed) / 2, abs=0.01)]
    drawing_is(page, values, "side")
    screenshot(page, f"tire-{typed}-side")
    drawing_is(page, values, "chainstays")
    screenshot(page, f"tire-{typed}-chainstays")
