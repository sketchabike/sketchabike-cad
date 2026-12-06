# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown in the web page (PRD FR-5, FR-10, FR-18, FR-30).

The page's engine builds the crown and cuts the blades at its sockets; its STL matches the
core's. The Side tab draws the crown's outline. Blades that would overlap the steerer at the
crown are refused as every refusal is: the core's text in red, the last drawing grayed, and the
downloads disabled.
"""

import re

import pytest
from conftest import (core_text, download, expect_downloads, field, open_ready, retype,
                      screenshot, wait_text)
from playwright.sync_api import expect
from test_files import bounding_box, load, triangles, volume
from test_form import core_side_svg, dom_items, svg_items

from sabcad.design_io import to_json
from sabcad.numbers import warnings_text
from sabcad.params import defaults
from sabcad.validate import check
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.web

SPACING = "Fork blade spacing at crown (mm)"


@pytest.mark.pythonscad
@pytest.mark.parametrize("changes", [{}, {"fork_blade_spacing_crown": 90.0,
                                          "fork_blade_od": 30.0}], ids=["defaults", "wide"])
def test_the_engine_builds_the_crown(page, site, tmp_path, changes):
    """FR-10, FR-30: the page's STL for the defaults, and for wide blades, passes check_stl and
    has the native STL's volume (within 0.5 mm3) and bounding box (within 0.001 mm), so the
    engine builds the crown's stadium, bore and sockets as the core does."""
    from sabcad_3d.solids import stl_bytes  # needs the pythonscad module

    values = {**defaults(), **changes}
    frame, problems = check(values)
    assert problems == []
    open_ready(page, site)
    for name, value in changes.items():
        label = SPACING if name == "fork_blade_spacing_crown" else "Fork blade outside diameter (mm)"
        retype(field(page, label), f"{value:.2f}")
    wait_text(page, "#numbers", core_text(values))
    web = download(page, "STL").path()
    check_stl(web)
    native = triangles(stl_bytes(frame, values, tmp_path))
    downloaded = triangles(web.read_bytes())
    assert volume(downloaded) == pytest.approx(volume(native), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(native), abs=0.001)


def test_the_side_tab_draws_the_crown(page, site):
    """FR-18: the Side tab shows the same items as the core's Side drawing, the crown's outline
    among them."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    assert dom_items(side) == svg_items(core_side_svg(defaults()))
    screenshot(page, "crown-side")


def test_overlapping_blades_are_refused(page, site):
    """FR-5, FR-30: a blade spacing under the blade OD + steerer OD + 2 mm (56 mm) shows the core's
    refusal, "Fork blades overlap the steerer at the crown", in the problems box, grays the
    drawing, and disables the downloads; 56 mm itself is fine."""
    open_ready(page, site)
    retype(field(page, SPACING), "55.99")
    wait_text(page, "#problems", core_text({**defaults(), "fork_blade_spacing_crown": 55.99}))
    expect(page.locator("#problems")).to_contain_text(
        "Fork blades overlap the steerer at the crown")
    expect(page.locator("#drawing")).to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=False)
    screenshot(page, "crown-refused")
    retype(field(page, SPACING), "56.00")
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator("#drawing")).not_to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=True)


def test_a_socket_near_the_steerer_is_warned(page, site, tmp_path):
    """FR-5, FR-30: a blade tapered to 10 over 20 mm at the crown, at 41 mm spacing, is not
    refused but its socket (25.4 wide at the bottom face) cuts into the steerer's bore: the page
    shows the core's one warning, in the warnings box, and keeps the downloads on."""
    values = {**defaults(), "fork_blade_taper_end": "crown", "fork_blade_taper_od": 10.0,
              "fork_blade_taper_length": 20.0, "fork_blade_spacing_crown": 41.0}
    frame, problems = check(values)
    assert problems == [] and len(frame.warnings) == 1
    path = tmp_path / "near.sabcad.json"
    path.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    load(page, path)
    wait_text(page, "#numbers", core_text(values))
    wait_text(page, "#warnings", warnings_text(frame))
    expect(page.locator("#warnings")).to_contain_text(
        "Fork blade sockets come within 2 mm of the steerer at the crown")
    expect(page.locator("#problems")).to_be_hidden()
    expect_downloads(page, enabled=True)
    screenshot(page, "crown-warned")
