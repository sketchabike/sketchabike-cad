# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The chainstay overhang warning and the inset's hint on the web page (PRD FR-5, FR-15b,
FR-28).

Every test types real keys into the built page, as a person would, and compares what the page
shows with the core's own output for the same values.
"""

import re

import pytest
from conftest import (core_text, core_type_problem, expect_downloads, field, open_ready, retype,
                      screenshot, wait_text)
from playwright.sync_api import expect

from sabcad.numbers import warnings_text
from sabcad.params import defaults
from sabcad.validate import check

pytestmark = pytest.mark.web

INSET = "Chainstay inset at BB shell face (mm)"
HEAD_ANGLE = "Head tube angle (deg)"
OVERHANG = "Warning: Chainstays overhang the BB shell faces by 3.27 mm (cs_inset_bb)."
STALE = re.compile(r"\bstale\b")


def test_overhang_note_shows_and_clears(page, site):
    """FR-5, FR-28: an inset of -3.27 is valid but warned. The page shows the core's warning
    line, "Warning: <message>", in an amber status note by the drawing, and the drawing
    stays live: not grayed, the downloads enabled, and the numbers the core's for those
    values (the derived spacing at the BB, 48.0). A reply without warnings clears the note:
    one with problems (Head tube angle 95), and a valid one (inset 0.5)."""
    page.set_viewport_size({"width": 1280, "height": 800})
    open_ready(page, site)
    note = page.locator("#warnings")
    drawing = page.locator("#drawing")
    expect(note).to_be_hidden()
    expect(note).to_have_attribute("role", "status")
    overhang = {**defaults(), "cs_inset_bb": -3.27}
    assert warnings_text(check(overhang)[0]) == OVERHANG
    retype(field(page, INSET), "-3.27")
    wait_text(page, "#numbers", core_text(overhang))
    wait_text(page, "#warnings", OVERHANG)
    expect(note).to_be_visible()
    assert "Chainstay spacing at BB (mm): 48.0" in core_text(overhang).splitlines()
    expect(drawing).not_to_have_class(STALE)
    expect(page.locator("#problems")).to_be_hidden()
    expect_downloads(page, enabled=True)
    screenshot(page, "overhang-warning")

    retype(field(page, HEAD_ANGLE), "95")
    wait_text(page, "#problems", core_text({**overhang, "head_angle": 95.0}))
    expect(note).to_be_hidden()
    retype(field(page, HEAD_ANGLE), "72.00")
    wait_text(page, "#warnings", OVERHANG)
    expect(note).to_be_visible()

    retype(field(page, INSET), "0.5")
    wait_text(page, "#numbers", core_text({**defaults(), "cs_inset_bb": 0.5}))
    expect(note).to_be_hidden()
    expect(drawing).not_to_have_class(STALE)


def test_three_decimal_inset_is_a_problem(page, site):
    """FR-15b, FR-5: an inset typed with a third decimal, -0.004, is refused with the core's
    problem, as any input is; it never shows as a "0.00 mm" overhang."""
    open_ready(page, site)
    problem = core_type_problem({**defaults(), "cs_inset_bb": -0.004})
    assert "more than two decimals (cs_inset_bb)" in problem
    retype(field(page, INSET), "-0.004")
    wait_text(page, "#problems", problem)
    expect(page.locator("#warnings")).to_be_attached()
    expect(page.locator("#warnings")).to_be_hidden()
    expect(page.locator("#drawing")).to_have_class(STALE)
    expect_downloads(page, enabled=False)
    assert "0.00 mm" not in page.locator("body").inner_text()


def test_inset_tooltip_has_hint(page, site):
    """FR-15b: the web form shows a parameter's hint in its input's tooltip, after the range
    and step: the inset's tooltip says what its sign means."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    expect(field(page, INSET)).to_have_attribute(
        "title", "-20 to 30 mm, in steps of 0.01\n"
                 "positive: inside the shell face; negative: overhang")
