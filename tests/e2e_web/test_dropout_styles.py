# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The dropout styles in the web page (PRD FR-11, FR-27, FR-28, FR-29, FR-30).

The page shows the rear and front dropout choices with their labels, redraws the Chainstays tab for
each rear style, builds the 3D model for every style, and downloads the same files as the
core makes for a design with those styles.
"""

import datetime
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

import pdf_tools
from conftest import core_text, download, field, open_ready, screenshot, wait_text
from playwright.sync_api import expect
from test_3d import drawn, open_3d, wait_model
from test_files import FILE_PROBLEMS, bounding_box, load, shown, triangles, volume
from test_form import core_chainstays_svg, core_side_svg, dom_items, svg_items

from sabcad.design_io import to_json
from sabcad.drawing.sheet import make_pdf
from sabcad.params import PARAMS, defaults
from sabcad.validate import check, safe_name
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.web

REAR = next(p for p in PARAMS if p.name == "rear_dropout")
FRONT = next(p for p in PARAMS if p.name == "front_dropout")
REAR_LABELS = ["Vertical, with derailleur hanger", "Vertical, no hanger",
               "Track end, rear-facing", "Plate (simple block)", "Not listed (cut to fit)"]
FRONT_LABELS = ["Vertical fork end", "Plate (simple block)", "Not listed (cut to fit)"]


def choose(page, name: str, value: str) -> None:
    """Choose a style in its list, as a person would, and wait for the update it causes (a
    style may leave every number as it was, so the numbers cannot say when it is done)."""
    control = page.locator(f'#inputs [name="{name}"]')
    if control.input_value() == value:
        return
    before = page.locator("#drawing").get_attribute("data-update-id")
    control.select_option(value)
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)


def options(page, name: str) -> list[str]:
    return page.locator(f'#inputs [name="{name}"] option').all_text_contents()


def selected(page, name: str) -> str:
    return page.locator(f'#inputs [name="{name}"]').evaluate(
        "(e) => e.options[e.selectedIndex].text")


def test_dropout_inputs_show_labels(page, site):
    """FR-27, FR-11: the Rear dropout list shows its five labels in order, "Vertical, with
    derailleur hanger" selected; the Front dropout list shows "Vertical fork end" selected and
    "Plate (simple block)"."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    assert options(page, "rear_dropout") == REAR_LABELS
    assert selected(page, "rear_dropout") == "Vertical, with derailleur hanger"
    assert options(page, "front_dropout") == FRONT_LABELS
    assert selected(page, "front_dropout") == "Vertical fork end"
    assert field(page, "Rear dropout").input_value() == "vertical_hanger"
    assert field(page, "Front dropout").input_value() == "vertical"
    assert list(REAR.choice_labels) == REAR_LABELS
    assert list(FRONT.choice_labels) == FRONT_LABELS
    page.locator("#group-rear-triangle").scroll_into_view_if_needed()
    screenshot(page, "dropout-form")


@pytest.mark.parametrize("style", REAR.choices)
def test_each_rear_style_redraws_rear_tab(page, site, style):
    """FR-28, FR-18: for each rear style the Chainstays tab shows the core's views for those
    values, element by element, and the Side tab is the core's side view for them: it draws
    that style's dropout and the stays end at their tangs (FR-18), so it differs from the
    default's for every other style but the first (a different shape or a plate), and the
    vertical style without a hanger has the default's outline less the hanger."""
    values = {**defaults(), "rear_dropout": style}
    open_ready(page, site)
    side_before = dom_items(page.locator("#view-side svg"))
    assert side_before == svg_items(core_side_svg(defaults()))
    choose(page, "rear_dropout", style)
    wait_text(page, "#numbers", core_text(values))
    page.get_by_role("tab", name="Chainstays").click()
    rear = page.locator("#view-chainstays svg")
    expect(rear).to_be_visible()
    assert dom_items(rear) == svg_items(core_chainstays_svg(values))
    screenshot(page, f"chainstays-{style}")
    page.get_by_role("tab", name="Side").click()
    side = dom_items(page.locator("#view-side svg"))
    assert side == svg_items(core_side_svg(values))
    assert (side == side_before) == (style == "vertical_hanger")


STYLES_3D = [(rear, "vertical") for rear in REAR.choices] + [("vertical_hanger", "plate")]


@pytest.mark.webgl
@pytest.mark.parametrize("rear, front", STYLES_3D, ids=[f"{r}-{f}" for r, f in STYLES_3D])
def test_3d_renders_every_style(page, site, rear, front):
    """FR-29, FR-11: with each rear style (front vertical), and with the front plate, the 3D
    tab shows the model of those values: more than 1000 triangles, all of it in view, lit
    (at least three gray levels), as the test of the default model reads it."""
    open_ready(page, site)
    choose(page, "rear_dropout", rear)
    choose(page, "front_dropout", front)
    open_3d(page)
    wait_model(page)
    assert int(page.locator("#view-3d").get_attribute("data-triangles")) > 1000
    shot = drawn(page)
    left, top, right, bottom = shot["box"]
    assert shot["count"] > 0.02 * shot["width"] * shot["height"], shot
    assert left > 0 and top > 0, shot
    assert right < shot["width"] - 1 and bottom < shot["height"] - 1, shot
    assert shot["interior"] > shot["count"] / 4, shot
    assert sum(n > 0.02 * shot["interior"] for n in shot["levels"]) >= 3, shot
    screenshot(page, f"3d-{rear}-{front}")


STYLE_DOWNLOADS = [("track", "plate"), ("vertical", "vertical")]


@pytest.mark.pythonscad
@pytest.mark.parametrize("rear, front", STYLE_DOWNLOADS, ids=[f"{r}-{f}" for r, f in STYLE_DOWNLOADS])
def test_style_downloads_match_core(page, site, tmp_path, rear, front):
    """FR-30, FR-13: with rear `track` and front `plate`, and with rear `vertical` (no hanger),
    the PDF and the design JSON are byte-identical to the core's; the STL passes `check_stl`,
    its volume within 0.5 mm3 and its bounding box within 0.001 mm of the native STL."""
    from sabcad_3d.solids import stl_bytes  # needs the pythonscad module

    values = {**defaults(), "rear_dropout": rear, "front_dropout": front}
    frame, problems = check(values)
    assert problems == []
    open_ready(page, site)
    choose(page, "rear_dropout", rear)
    choose(page, "front_dropout", front)
    wait_text(page, "#numbers", core_text(values))

    pdf = Path(download(page, "PDF").path())
    dates = set(re.findall(r"Date: (\d{4}-\d{2}-\d{2})", pdf_tools.text(pdf)))
    assert len(dates) == 1, dates
    (date,) = dates
    today = datetime.date.today()
    assert date in {(today + datetime.timedelta(days=d)).isoformat() for d in (-1, 0, 1)}
    assert pdf.read_bytes() == make_pdf(frame, values, date)

    saved = download(page, "Save JSON")
    assert saved.suggested_filename == safe_name("Untitled") + ".sabcad.json"
    assert Path(saved.path()).read_bytes() == to_json(values).encode("utf-8")

    web = Path(download(page, "STL").path())
    check_stl(web)
    native = triangles(stl_bytes(frame, values, tmp_path))
    downloaded = triangles(web.read_bytes())
    assert volume(native) > 0
    assert volume(downloaded) == pytest.approx(volume(native), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(native), abs=0.001)


def test_load_keeps_dropout_styles(page, site, tmp_path):
    """FR-30, FR-31, FR-13: a design file with rear `track` and front `plate`, read through
    Load JSON, shows both choices in the lists, draws the core's Chainstays view for it, and a
    following Save writes both styles back, byte for byte."""
    values = {**defaults(), "rear_dropout": "track", "front_dropout": "plate"}
    design = tmp_path / "styled.sabcad.json"
    design.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    before = page.locator("#drawing").get_attribute("data-update-id")
    load(page, design)
    # The styles leave every number as it was: wait for the update the load causes.
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    wait_text(page, "#numbers", core_text(values))
    expect(page.locator(FILE_PROBLEMS)).to_be_hidden()
    assert selected(page, "rear_dropout") == "Track end, rear-facing"
    assert selected(page, "front_dropout") == "Plate (simple block)"
    assert shown(page)["rear_dropout"] == "track" and shown(page)["front_dropout"] == "plate"
    page.get_by_role("tab", name="Chainstays").click()
    rear = page.locator("#view-chainstays svg")
    expect(rear).to_be_visible()
    assert dom_items(rear) == svg_items(core_chainstays_svg(values))
    saved = download(page, "Save JSON")
    assert Path(saved.path()).read_bytes() == to_json(values).encode("utf-8")


# Pairs whose models differ: the hanger and the track end against the plate (rear), and the
# vertical fork end against the plate (front).
MODEL_STYLES = [("vertical_hanger", "vertical"), ("vertical", "vertical"), ("track", "vertical"),
                ("plate", "vertical"), ("vertical_hanger", "plate")]


@pytest.mark.webgl
@pytest.mark.pythonscad
def test_3d_model_follows_style(page, site, tmp_path):
    """FR-29, FR-32: the 3D view's mesh changes with each style. Its triangle count
    (`data-triangles`) is the count of the STL the page downloads for those values (one cache
    serves both), and that STL's volume and bounding box match the native STL's. The counts
    differ between the hanger, the track end and the plate (rear), and between the vertical
    fork end and the plate (front)."""
    from sabcad_3d.solids import stl_bytes  # needs the pythonscad module

    open_ready(page, site)
    open_3d(page)
    wait_model(page)
    counts = {}
    for rear, front in MODEL_STYLES:
        values = {**defaults(), "rear_dropout": rear, "front_dropout": front}
        frame, problems = check(values)
        assert problems == []
        choose(page, "rear_dropout", rear)
        choose(page, "front_dropout", front)
        wait_model(page)
        shown_count = int(page.locator("#view-3d").get_attribute("data-triangles"))
        web = Path(download(page, "STL").path())
        check_stl(web)
        downloaded = triangles(web.read_bytes())
        assert shown_count == len(downloaded), (rear, front)
        native = triangles(stl_bytes(frame, values, tmp_path))
        assert volume(downloaded) == pytest.approx(volume(native), abs=0.5), (rear, front)
        assert bounding_box(downloaded) == pytest.approx(bounding_box(native), abs=0.001)
        counts[rear, front] = shown_count
    assert len({counts[("vertical_hanger", "vertical")], counts[("vertical", "vertical")],
                counts[("track", "vertical")], counts[("plate", "vertical")]}) == 4, counts
    assert counts[("vertical_hanger", "plate")] != counts[("vertical_hanger", "vertical")], counts
