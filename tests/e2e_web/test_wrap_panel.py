# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The wrap-around seat stay in the panel, and the rule that the first design is clean (PRD
FR-5, FR-15b, FR-28, FR-31, FR-33).

Every test types, chooses and clicks in the built page, as a person would, and compares what
the page shows with the core's output for the same values.
"""

import pytest
from conftest import core_text, field, open_ready, screenshot, wait_ready, wait_text
from playwright.sync_api import expect
from test_3d import drawn, open_3d, wait_model
from test_form import core_seatstays_svg, dom_items, svg_items

from sabcad.params import PARAMS, defaults

pytestmark = pytest.mark.web

STYLE = "Seat stay top"
CAP_ANGLE = "Seat stay cap angle (deg)"
WRAP_RADIUS = "Seat stay wrap join radius (mm)"
WRAP = {**defaults(), "ss_top_style": "wraparound"}


def test_wrap_radius_follows_the_top_inputs(page, site):
    """FR-15b, FR-33: the Rear triangle group lists the seat stay wrap join radius right after
    the seat stay top style and the cap angle, in the order of `sabcad.params`. It is shown with
    the capped default, as the cap angle is for every style: 30.00, its range and hint in the
    tooltip."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(site)
    page.wait_for_selector("#inputs details")
    names = page.locator("#group-rear-triangle").evaluate(
        "(g) => [...g.querySelectorAll('input, select')].map((e) => e.name)")
    top = names.index("ss_top_style")
    assert names[top:top + 3] == ["ss_top_style", "ss_cap_angle", "ss_wrap_radius"]
    assert [p.name for p in PARAMS if p.name in names] == names  # the params' order
    radius = field(page, WRAP_RADIUS)
    expect(radius).to_be_visible()
    expect(radius).to_have_value("30.00")
    expect(radius).to_have_attribute(
        "title", "10 to 200 mm, in steps of 0.01\n"
                 "radius of the bend where each stay turns into the ring; wrap-around only")
    expect(field(page, CAP_ANGLE)).to_be_visible()  # the same pattern: shown for every style
    field(page, STYLE).scroll_into_view_if_needed()
    screenshot(page, "wrap-panel-stay-inputs")


def test_wrap_choice_fits_its_list(page, site):
    """FR-33: the seat stay top list is as wide as its longest label, "Wrap-around" included,
    at 1280 and at 320 px: no option's label is cut off."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    for width in (1280, 320):
        page.set_viewport_size({"width": width, "height": 800})
        style = field(page, STYLE)
        assert style.evaluate("""(select) => {
          const probe = document.createElement('span');
          probe.style.cssText = 'position:absolute;visibility:hidden;white-space:nowrap;'
            + 'font:' + getComputedStyle(select).font;
          document.body.append(probe);
          const widest = Math.max(...[...select.options].map((o) => {
            probe.textContent = o.text; return probe.getBoundingClientRect().width; }));
          probe.remove();
          return select.clientWidth >= widest && select.scrollWidth <= select.clientWidth;
        }"""), width
        assert page.evaluate("() => document.scrollingElement.scrollWidth "
                             "<= document.scrollingElement.clientWidth")


def test_choosing_wraparound_changes_the_drawing(page, site):
    """FR-28, FR-5a: choosing Wrap-around shows the core's Seat stays drawing and numbers for it,
    with no problem and no warning, and choosing Capped again shows the first drawing."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    page.get_by_role("tab", name="Seat stays").click()
    drawn = page.locator("#view-seatstays svg")
    capped = dom_items(drawn)
    before = page.locator("#drawing").get_attribute("data-update-id")
    field(page, STYLE).select_option("wraparound")
    wait_text(page, "#numbers", core_text(WRAP))
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    assert dom_items(drawn) == svg_items(core_seatstays_svg(WRAP))
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator("#warnings")).to_be_hidden()
    screenshot(page, "wrap-seatstays")
    before = page.locator("#drawing").get_attribute("data-update-id")
    field(page, STYLE).select_option("capped")
    wait_text(page, "#numbers", core_text(defaults()))
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    assert dom_items(drawn) == capped


@pytest.mark.webgl
def test_choosing_wraparound_changes_the_3d_model(page, site):
    """FR-29: with the 3D tab open, choosing Wrap-around draws the wrap model: a new STL of the
    shown update, and a different picture."""
    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    before = drawn(page)
    field(page, STYLE).select_option("wraparound")
    wait_text(page, "#numbers", core_text(WRAP))
    wait_model(page)
    assert drawn(page) != before
    screenshot(page, "wrap-3d")


# --- the first design is clean (product rule, PRD FR-5) -----------------------------------------

def first_load_is_clean(page) -> None:
    expect(page.locator("body")).to_have_attribute("data-engine", "ready")
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator("#problems")).to_have_text("")
    expect(page.locator("#warnings")).to_be_hidden()
    expect(page.locator("#warnings")).to_have_text("")
    expect(page.locator("#drawing")).not_to_have_class(r"stale")
    expect(page.locator("#view-side svg")).to_be_visible()


def test_first_load_shows_no_problems_and_no_warnings(page, site):
    """Product rule (FR-5): a fresh page (a new browser context, so nothing autosaved) opens on
    the default design with the engine ready, the drawing shown, no problem and no warning. The
    stay note, which is information on every design, is shown and is not a warning."""
    page.set_viewport_size({"width": 1280, "height": 800})
    page.add_init_script("window.__storedAtStart = localStorage.getItem('sabcad.values');")
    page.goto(site)
    wait_ready(page)
    assert page.evaluate("window.__storedAtStart") is None  # nothing autosaved before this load
    wait_text(page, "#numbers", core_text(defaults()))
    first_load_is_clean(page)
    expect(page.locator("#stay-note")).to_be_visible()
    screenshot(page, "wrap-first-load")


def test_a_warned_design_shows_its_warning_in_the_same_places(page, site):
    """Not vacuous: the elements the first-load test finds empty do show a warning for a design
    known to warn (Butted: the stays' ends are open on a seat tube this wide, FR-5a), and the
    page then stops being clean; Reset to defaults makes it clean again."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    field(page, STYLE).select_option("butted")
    wait_text(page, "#numbers", core_text({**defaults(), "ss_top_style": "butted"}))
    warnings = page.locator("#warnings")
    expect(warnings).to_be_visible()
    expect(warnings).to_contain_text("Warning: Butted seat stays overlap the seat tube")
    page.get_by_text("Menu", exact=True).click()
    page.get_by_role("button", name="Reset to defaults").click()
    wait_text(page, "#numbers", core_text(defaults()))
    expect(warnings).to_be_hidden()
    expect(page.locator("#problems")).to_be_hidden()
