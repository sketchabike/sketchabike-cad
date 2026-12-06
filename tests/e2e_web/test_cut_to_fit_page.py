# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The "Not listed (cut to fit)" dropout choice in the web page (PRD FR-11, FR-18, FR-19a, FR-20,
FR-28, FR-30).

Choosing it at an end draws the stays or blades to the axle with no dropout, and the page shows
the core's note under the drawing on the drawing tabs; the 3D tab does not show it. Choosing a
library dropout again leaves nothing of it behind. A saved design keeps the choice through Load,
and the page's STL matches the core's.
"""

import pytest
from conftest import core_text, download, field, open_ready, retype, wait_text
from playwright.sync_api import expect
from test_dropout_styles import choose, selected
from test_files import (FILE_PROBLEMS, bounding_box, load, refused_text, shown, triangles,
                        update_id, volume)
from test_form import (HEAD_ANGLE, core_chainstays_svg, core_seatstays_svg, core_side_svg,
                       dom_items, svg_items)

from sabcad.cli import design_from_text
from sabcad.design_io import to_json
from sabcad.dropouts import cut_notes
from sabcad.params import defaults
from sabcad.validate import check
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.web

LABEL = "Not listed (cut to fit)"
HANGER = "Vertical, with derailleur hanger"
REAR_NOTE = "Stays are drawn center to center to the axle; cut them to fit the dropout."
FRONT_NOTE = "Fork blades are drawn to the axle; cut them to fit the dropout."
NOTE = "#cut-note"


def note_text(page) -> str:
    return page.locator(NOTE).text_content()


def drawings_are_the_cores(page, values: dict) -> None:
    """The Side, Chainstays and Seat stays tabs show the core's drawings for `values`."""
    for tab, core in (("Side", core_side_svg), ("Chainstays", core_chainstays_svg),
                      ("Seat stays", core_seatstays_svg)):
        page.get_by_role("tab", name=tab, exact=True).click()
        view = page.locator(f"#view-{tab.lower().replace(' ', '')} svg")
        expect(view).to_be_visible()
        assert dom_items(view) == svg_items(core(values)), tab


def test_the_note_shows_and_the_drawings_are_the_cores(page, site):
    """FR-19a, FR-28: with the rear "Not listed (cut to fit)" the note is visible with the
    core's text, and the Side and Chainstays tabs draw what the core draws for the design."""
    values = {**defaults(), "rear_dropout": "cut_to_fit"}
    assert cut_notes(values) == (REAR_NOTE,)
    open_ready(page, site)
    expect(page.locator(NOTE)).to_be_hidden()
    choose(page, "rear_dropout", "cut_to_fit")
    wait_text(page, "#numbers", core_text(values))
    assert selected(page, "rear_dropout") == LABEL
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == REAR_NOTE
    drawings_are_the_cores(page, values)
    expect(page.locator(NOTE)).to_be_visible()


def test_the_3d_tab_hides_the_note(page, site):
    """FR-28: the note belongs to the drawings; the 3D tab does not show it, and the Side tab
    shows it again."""
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    expect(page.locator(NOTE)).to_be_visible()
    page.get_by_role("tab", name="3D", exact=True).click()
    expect(page.locator(NOTE)).to_be_hidden()
    page.get_by_role("tab", name="Side", exact=True).click()
    expect(page.locator(NOTE)).to_be_visible()


def test_both_ends_show_both_notes_rear_first(page, site):
    """FR-20: with both ends "Not listed (cut to fit)" the note has two lines, the rear's first,
    and the drawings are the core's."""
    values = {**defaults(), "rear_dropout": "cut_to_fit", "front_dropout": "cut_to_fit"}
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    choose(page, "front_dropout", "cut_to_fit")
    wait_text(page, "#numbers", core_text(values))
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == f"{REAR_NOTE}\n{FRONT_NOTE}"
    assert note_text(page) == "\n".join(cut_notes(values))
    drawings_are_the_cores(page, values)


def test_the_front_alone_shows_only_its_note(page, site):
    """FR-20: only the front end chosen shows only the front's line."""
    values = {**defaults(), "front_dropout": "cut_to_fit"}
    open_ready(page, site)
    choose(page, "front_dropout", "cut_to_fit")
    wait_text(page, "#numbers", core_text(values))
    assert note_text(page) == FRONT_NOTE
    drawings_are_the_cores(page, values)


def test_choosing_a_library_dropout_again_leaves_nothing(page, site):
    """FR-18, FR-19a: switching the rear back to "Vertical, with derailleur hanger" hides the
    note and the Side drawing is the core's default drawing again, the dropout drawn and the
    stays ending at their tangs; the front's note stays while its end is cut to fit."""
    open_ready(page, site)
    default_side = svg_items(core_side_svg(defaults()))
    choose(page, "rear_dropout", "cut_to_fit")
    choose(page, "front_dropout", "cut_to_fit")
    assert dom_items(page.locator("#view-side svg")) != default_side
    choose(page, "rear_dropout", "vertical_hanger")
    assert selected(page, "rear_dropout") == HANGER
    assert note_text(page) == FRONT_NOTE
    choose(page, "front_dropout", "vertical")
    wait_text(page, "#numbers", core_text(defaults()))
    expect(page.locator(NOTE)).to_be_hidden()
    assert note_text(page) == ""
    page.get_by_role("tab", name="Side", exact=True).click()
    assert dom_items(page.locator("#view-side svg")) == default_side
    drawings_are_the_cores(page, defaults())


def test_a_refused_design_shows_no_note(page, site):
    """FR-28: a design the core refuses has no note, whatever its dropouts; the page then
    shows the problems, and the note returns with a valid design."""
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    expect(page.locator(NOTE)).to_be_visible()
    retype(field(page, HEAD_ANGLE), "95")
    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator(NOTE)).to_be_hidden()
    retype(field(page, HEAD_ANGLE), "72")
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == REAR_NOTE


def test_load_keeps_the_choice_and_the_note(page, site, tmp_path):
    """FR-30, FR-31: a design file with both ends "Not listed (cut to fit)", read through Load
    JSON, shows both choices and both notes, draws the core's drawings, and Save writes it back
    byte for byte."""
    values = {**defaults(), "rear_dropout": "cut_to_fit", "front_dropout": "cut_to_fit"}
    design = tmp_path / "cut.sabcad.json"
    design.write_text(to_json(values), encoding="utf-8")
    open_ready(page, site)
    before = page.locator("#drawing").get_attribute("data-update-id")
    load(page, design)
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    wait_text(page, "#numbers", core_text(values))
    expect(page.locator(FILE_PROBLEMS)).to_be_hidden()
    assert selected(page, "rear_dropout") == LABEL
    assert selected(page, "front_dropout") == LABEL
    assert shown(page)["rear_dropout"] == "cut_to_fit"
    assert shown(page)["front_dropout"] == "cut_to_fit"
    assert note_text(page) == f"{REAR_NOTE}\n{FRONT_NOTE}"
    drawings_are_the_cores(page, values)
    saved = download(page, "Save JSON")
    assert saved.path().read_bytes() == to_json(values).encode("utf-8")


def test_a_refused_load_leaves_a_shown_cut_to_fit_design_as_it_was(page, site, tmp_path):
    """FR-30, FR-20: a file the page refuses changes nothing of a shown `cut_to_fit` design: the
    note keeps its text, the rear select its choice, and the Side drawing is still the core's."""
    values = {**defaults(), "rear_dropout": "cut_to_fit"}
    refused = tmp_path / "notes.json"
    refused.write_text("These are notes, not a design.\n", encoding="utf-8")
    _, _, problems = design_from_text(refused.read_text(encoding="utf-8"))
    assert problems
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    wait_text(page, "#numbers", core_text(values))
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == REAR_NOTE
    inputs, update = shown(page), update_id(page)
    load(page, refused)
    wait_text(page, FILE_PROBLEMS, refused_text(f"Could not load {refused.name}:", problems))
    assert shown(page) == inputs
    assert update_id(page) == update, "a refused load sends no update"
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == REAR_NOTE
    assert selected(page, "rear_dropout") == LABEL
    page.get_by_role("tab", name="Side", exact=True).click()
    assert dom_items(page.locator("#view-side svg")) == svg_items(core_side_svg(values))


@pytest.mark.pythonscad
def test_the_page_stl_matches_the_native_stl(page, site, tmp_path):
    """FR-30, FR-29: with the rear "Not listed (cut to fit)" the page's STL passes check_stl and
    has the native STL's volume (within 0.5 mm3) and bounding box (within 0.001 mm)."""
    from sabcad_3d.solids import stl_bytes  # needs the pythonscad module

    values = {**defaults(), "rear_dropout": "cut_to_fit"}
    frame, problems = check(values)
    assert problems == []
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    wait_text(page, "#numbers", core_text(values))
    web = download(page, "STL").path()
    check_stl(web)
    native = triangles(stl_bytes(frame, values, tmp_path))
    downloaded = triangles(web.read_bytes())
    assert volume(native) > 0
    assert volume(downloaded) == pytest.approx(volume(native), abs=0.5)
    assert bounding_box(downloaded) == pytest.approx(bounding_box(native), abs=0.001)


def test_reset_to_defaults_leaves_no_note(page, site):
    """FR-31, FR-20: with both ends "Not listed (cut to fit)" and the note shown, "Reset to
    defaults" hides the note, shows the defaults' dropout labels, and the Side drawing is the
    core's default drawing."""
    open_ready(page, site)
    choose(page, "rear_dropout", "cut_to_fit")
    choose(page, "front_dropout", "cut_to_fit")
    expect(page.locator(NOTE)).to_be_visible()
    assert note_text(page) == f"{REAR_NOTE}\n{FRONT_NOTE}"
    before = page.locator("#drawing").get_attribute("data-update-id")
    page.get_by_text("Menu", exact=True).click()
    page.get_by_role("button", name="Reset to defaults").click()
    expect(page.locator('#inputs [name="rear_dropout"]')).to_have_value("vertical_hanger")
    # The dropouts leave every number as it was: wait for the update the reset causes.
    page.wait_for_function(
        "(id) => document.getElementById('drawing').dataset.updateId !== id", arg=before)
    wait_text(page, "#numbers", core_text(defaults()))
    expect(page.locator(NOTE)).to_be_hidden()
    assert note_text(page) == ""
    assert selected(page, "rear_dropout") == HANGER
    assert selected(page, "front_dropout") == "Vertical fork end"
    page.get_by_role("tab", name="Side", exact=True).click()
    assert dom_items(page.locator("#view-side svg")) == svg_items(core_side_svg(defaults()))
