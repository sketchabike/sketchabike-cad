# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The dropouts in the Side tab, and no note about the axle (PRD FR-18, FR-19, FR-28, FR-30).

The Side tab draws both dropouts, and the stays and blades end at them; the page has no line
saying the stays are drawn to the axle. Every test loads the built page, as a person would.
"""

import pytest
from conftest import core_text, open_ready, screenshot, wait_text
from playwright.sync_api import expect
from test_dropout_styles import choose
from test_form import core_side_svg, dom_items, svg_items

from sabcad.params import defaults

pytestmark = pytest.mark.web

DRAWING_TABS = ("#tab-side", "#tab-chainstays", "#tab-seatstays")


def test_a_fresh_side_tab_draws_both_dropouts(page, site):
    """FR-18: on a fresh first load the Side tab shows the rear and the front dropout as
    outline groups with lines in them, the rear's with the hanger's eye, and the stays' and
    blade's outlines among its items equal to the core's Side drawing's."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    for end in ("Rear", "Front"):
        group = side.locator(f'g[data-tag="OutlineDropout{end}"]')
        expect(group).to_have_count(1)
        assert group.locator("line, polyline, path, circle").count() > 0, end
    expect(side.locator('g[data-tag="OutlineDropoutRear"] circle')).to_have_count(1)  # the eye
    expect(side.locator('g[data-tag="OutlineDropoutFront"] circle')).to_have_count(0)
    assert dom_items(side) == svg_items(core_side_svg(defaults()))
    screenshot(page, "side-dropouts")


@pytest.mark.parametrize("rear,front", [("plate", "plate"), ("track", "vertical")])
def test_the_side_tab_follows_the_dropout_style(page, site, rear, front):
    """FR-11, FR-18: choosing other dropout styles redraws the Side tab as the core does (the
    `plate` styles as rectangles, the stays and blades running to the nodes)."""
    open_ready(page, site)
    values = {**defaults(), "rear_dropout": rear, "front_dropout": front}
    choose(page, "rear_dropout", rear)
    choose(page, "front_dropout", front)
    wait_text(page, "#numbers", core_text(values))
    page.get_by_role("tab", name="Side").click()
    assert dom_items(page.locator("#view-side svg")) == svg_items(core_side_svg(values))
    screenshot(page, f"side-dropouts-{rear}-{front}")


def test_no_stay_note_on_any_tab(page, site):
    """FR-28: no tab shows a note that the stays are drawn to the axle."""
    open_ready(page, site)
    for tab in (*DRAWING_TABS, "#tab-3d"):
        page.click(tab)
        expect(page.locator("#stay-note")).to_have_count(0)
        expect(page.locator("body")).not_to_contain_text("Stays are drawn")
