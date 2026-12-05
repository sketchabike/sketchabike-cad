# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The seat stay offset over the whole seat tube on the web page (PRD 5.2, FR-5, FR-28, FR-30).

The panel reads its ranges from the core's params, so a negative offset is typed like any
other number. Every test types real keys and compares what the page shows with the core's own
output for the same values.
"""

import re

import pytest
from conftest import core_text, expect_downloads, field, open_ready, retype, screenshot, wait_text
from playwright.sync_api import expect
from test_form import core_seatstays_svg, core_side_svg, dom_items, svg_items

from sabcad.params import defaults
from sabcad.validate import check

pytestmark = pytest.mark.web

OFFSET = "Diamond seat stay offset (mm)"
EXTENSION = "Seat tube extension (mm)"
STALE = re.compile(r"\bstale\b")


def test_a_negative_offset_is_accepted_and_drawn(page, site):
    """With a 60 mm seat tube extension, typing -10 in the offset (10 mm up the extension)
    is accepted: no problem, the downloads stay enabled, and the Side and Seat stays tabs show the
    core's views for these values. The input's own range is not violated (the field accepts
    the minus sign)."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    retype(field(page, EXTENSION), "60")
    long = {**defaults(), "seat_tube_extension": 60.0}
    wait_text(page, "#numbers", core_text(long))

    retype(field(page, OFFSET), "-10")
    values = {**long, "seat_stay_offset": -10.0}
    assert check(values)[1] == []
    wait_text(page, "#numbers", core_text(values))
    expect(field(page, OFFSET)).to_have_value("-10")
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator("#drawing")).not_to_have_class(STALE)
    expect_downloads(page, enabled=True)
    assert dom_items(page.locator("#view-side svg")) == svg_items(core_side_svg(values))
    page.get_by_role("tab", name="Seat stays").click()
    assert dom_items(page.locator("#view-seatstays svg")) == svg_items(core_seatstays_svg(values))
    screenshot(page, "seat-stay-offset-negative-seatstays")
    page.get_by_role("tab", name="Side").click()
    screenshot(page, "seat-stay-offset-negative-side")


def test_an_offset_too_close_to_the_seat_tube_top_is_refused(page, site):
    """Typing -56 with the 60 mm extension puts the stay's solid less than 1 mm below the
    seat tube's top end (the limit for the defaults' square cap is a little over -53): the
    page shows the core's problem text, which holds the 1 mm top end refusal, grays the
    drawing and disables the downloads; typing -10 again clears it."""
    open_ready(page, site)
    retype(field(page, EXTENSION), "60")
    long = {**defaults(), "seat_tube_extension": 60.0}
    wait_text(page, "#numbers", core_text(long))
    drawing_before = dom_items(page.locator("#view-side svg"))

    retype(field(page, OFFSET), "-56")
    values = {**long, "seat_stay_offset": -56.0}
    text = core_text(values)
    assert "seat tube's top end" in text and "at least 1 mm" in text
    wait_text(page, "#problems", text)
    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#drawing")).to_have_class(STALE)
    expect_downloads(page, enabled=False)
    assert dom_items(page.locator("#view-side svg")) == drawing_before
    screenshot(page, "seat-stay-offset-top-end-refused")

    retype(field(page, OFFSET), "-10")
    expect(page.locator("#problems")).to_be_hidden()
    expect_downloads(page, enabled=True)
