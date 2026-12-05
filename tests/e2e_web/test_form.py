# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The form, the frame numbers and the live drawings (PRD FR-27, FR-28, FR-32).

Every test types real keys into the built page, as a person would, and compares what the page
shows with the core's own output for the same values. A few tests serve a changed copy of the
bridge or the worker through Playwright's routing (a test double at the network level, not a
page hook): it slows updates down, raises inside the bridge, answers malformed or unasked-for
replies, or aborts the engine, for chosen inputs.
"""

import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: fit

from conftest import (BRIDGE, SHOTS, core_text, core_type_problem, expect_downloads, field,
                      open_ready, retype, screenshot, serve_bridge, wait_ready, wait_text)
from playwright.sync_api import expect

from sabcad.drawing.compose import screen_margin, tab_views
from sabcad.drawing.svg import view_svg
from sabcad.pdf.writer import DASHES_MM, WIDTHS_MM, _num
from sabcad.params import GROUPS, PARAMS, defaults
from sabcad.validate import check

pytestmark = pytest.mark.web

GRID_GROUPS = ("Tapers", "Curves")  # closed on load; a grid of rows (FR-33)


def unit_label(p) -> str:
    """The form's field label, "<label> (<unit>)", or the label alone (FR-1, FR-27); the page
    builds it in app.js, so the test states it independently. The grids' inputs are
    named by the full label alone (aria-label; the unit is in its column header, FR-33)."""
    return p.label if p.group in GRID_GROUPS else f"{p.label} ({p.unit})" if p.unit else p.label

SEAT_ANGLE = "Seat tube angle (deg)"
HEAD_ANGLE = "Head tube angle (deg)"
DATA = "**/engine/pythonscad.data"
LOAD_FAILED = "The engine could not load"
LOADING = "Loading the engine…"
CRASHED = "The engine stopped unexpectedly"


# --- what the core shows (at the page's margin, from the bridge) ---------------------------

TABS = {"Side": "side", "Chainstays": "chainstays", "Seat stays": "seatstays"}  # FR-28: tab -> key


def core_tab_svg(values: dict, tab: str = "side") -> str:
    """The SVG the core makes for the drawing tab `tab` ("side", "chainstays" or "seatstays")."""
    frame, problems = check(values)
    assert problems == []
    view = tab_views(frame, values)[tab]
    return view_svg(view, margin=screen_margin(view))


def core_side_svg(values: dict) -> str:
    return core_tab_svg(values, "side")


def core_chainstays_svg(values: dict) -> str:
    return core_tab_svg(values, "chainstays")


def core_seatstays_svg(values: dict) -> str:
    return core_tab_svg(values, "seatstays")


# --- comparing drawings by what they draw (browsers re-serialise SVG markup) ------------------

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _rounded(value: str) -> str:
    """Every number in an attribute value rounded to 0.001."""
    return _NUMBER.sub(lambda m: f"{float(m.group()) + 0.0:.3f}".replace("-0.000", "0.000"),
                       value)


def _items(elements) -> list:
    return [[tag, {k: _rounded(v) for k, v in attrs.items()}, text]
            for tag, attrs, text in elements]


def svg_items(markup: str) -> list:
    """[element name, attributes with numbers rounded, text of a leaf] in document order."""
    root = ET.fromstring(markup)
    return _items([e.tag.rsplit("}", 1)[-1], dict(e.attrib),
                   "".join(e.itertext()) if len(e) == 0 else ""] for e in root.iter())


DOM_ITEMS = """(svg) => [svg, ...svg.querySelectorAll('*')].map((e) => [
  e.localName,
  Object.fromEntries([...e.attributes].filter((a) => a.name !== 'xmlns')
                     .map((a) => [a.name, a.value])),
  e.children.length ? '' : e.textContent])"""


def dom_items(svg) -> list:
    return _items(svg.evaluate(DOM_ITEMS))


# --- the tests ----------------------------------------------------------------------------

FORM = """() => [...document.querySelectorAll('#inputs details')].map((d) => ({
  group: d.querySelector('summary').textContent,
  open: d.open,
  fields: [...d.querySelectorAll('input, select')].map((e) => ({
    label: e.labels.length === 1 ? e.labels[0].textContent : e.getAttribute('aria-label'),
    name: e.name,
    kind: e.localName === 'select' ? 'select' : e.type,
    value: e.value,
    title: e.title,
    options: e.localName === 'select' ? [...e.options].map((o) => [o.value, o.text]) : null,
  })),
}))"""


def _expected_field(p) -> dict:
    if p.choices is not None:
        return {"label": unit_label(p), "name": p.name, "kind": "select", "value": p.default,
                "title": "", "options": [list(o) for o in zip(p.choices, p.choice_labels)]}
    if isinstance(p.default, str):
        return {"label": unit_label(p), "name": p.name, "kind": "text", "value": p.default,
                "title": "", "options": None}
    title = f"{p.minimum:g} to {p.maximum:g} {p.unit}, in steps of {p.step:g}"
    return {"label": unit_label(p), "name": p.name, "kind": "text",
            "value": f"{p.default:.2f}",
            "title": f"{title}\n{p.hint}" if p.hint else title,
            "options": None}


def test_form_matches_params(page, site):
    """FR-27, FR-15b, FR-11: the form is generated from PARAMS. Every input is there, in
    the same groups and order, all groups open but Tapers and Curves, labelled "label (unit)" (a hint is not
    part of the label),
    with the range and 0.01 step shown in the tooltip, and the hint, if any, on the
    tooltip's next line; numbers to two decimals, the design name as text, and each choice
    input (the layout, the seat stay top, the dropout styles) a list whose entries show the
    choices' labels from params and hold their keys. Number fields are text fields, so that
    what is typed reaches the core as typed and the core judges it."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    expected = [{"group": g, "open": g not in GRID_GROUPS,
                 "fields": [_expected_field(p) for p in PARAMS if p.group == g]}
                for g in GROUPS]
    assert page.evaluate(FORM) == expected


# For each option of each choice list: the width the browser needs to show that option in
# full (a hidden copy of the list, styled the same, holding only that option, at its natural
# width), and the list's own width. Then how far the inputs pane and the page scroll sideways.
OPTIONS_FIT_JS = """() => {
  const fits = [...document.querySelectorAll('#inputs select')].flatMap((select) => {
    const width = select.getBoundingClientRect().width;
    return [...select.options].map((option) => {
      const probe = select.cloneNode(false);
      probe.removeAttribute('id');
      probe.removeAttribute('name');
      probe.append(new Option(option.text, option.value));
      probe.style.cssText = 'position: absolute; visibility: hidden; width: max-content; '
        + 'min-width: 0; max-width: none;';
      select.parentElement.append(probe);
      const needed = probe.getBoundingClientRect().width;
      probe.remove();
      return [select.name, option.text, needed, width];
    });
  });
  const pane = document.getElementById('inputs');
  const root = document.scrollingElement;
  return {fits, pane: [pane.scrollWidth, pane.clientWidth],
          page: [root.scrollWidth, root.clientWidth]};
}"""
# FR-33's widths: a desktop; the narrow desktop's edges and the window the layout tests use;
# the phone's edge, the phone the layout tests use and a small phone.
CHOICE_VIEWPORTS = [(1280, 800), (1000, 700), (900, 700), (701, 700), (700, 844), (390, 844),
                 (320, 640)]


@pytest.mark.parametrize("context_options",
                         [{"viewport": {"width": w, "height": h}} for w, h in CHOICE_VIEWPORTS],
                         ids=[f"{w}x{h}" for w, h in CHOICE_VIEWPORTS])
def test_choice_labels_shown_in_full(page, site, context_options):
    """FR-27, FR-15b, FR-11, FR-33: every option of every choice list (the layout, the seat
    stay top, the dropout styles) shows its whole label in the list's box, at a desktop
    width, at the narrow desktop's and the phone's widths, and on a small phone, so "Vertical,
    with derailleur hanger" is never cut short. The labels are not shortened to fit: the
    lists make room, without the inputs pane or the page scrolling sideways. The Rear triangle
    group is saved as a screenshot for a check by eye."""
    page.goto(site)
    page.wait_for_selector("#inputs details")
    # A closed group lays out nothing (its lists measure 0 wide): open them all first.
    # (each click leaves the match list, so the first one is clicked again until none is left).
    for _ in range(len(GRID_GROUPS)):
        page.locator("#inputs details:not([open]) > summary").first.click()
    expect(page.locator("#inputs details:not([open])")).to_have_count(0)
    result = page.evaluate(OPTIONS_FIT_JS)
    assert {name for name, *_ in result["fits"]} == {p.name for p in PARAMS if p.choices}
    cut = [(name, text, round(needed, 1), round(width, 1))
           for name, text, needed, width in result["fits"] if needed > width + 0.5]
    assert cut == [], f"labels cut short (name, label, needed px, list px): {cut}"
    assert result["pane"][0] <= result["pane"][1], f"the inputs scroll sideways: {result}"
    assert result["page"][0] <= result["page"][1], f"the page scrolls sideways: {result}"
    rear = page.locator("#group-rear-triangle")
    rear.scroll_into_view_if_needed()
    width, height = context_options["viewport"].values()
    browser = page.context.browser.browser_type.name
    SHOTS.mkdir(parents=True, exist_ok=True)
    rear.screenshot(path=SHOTS / f"choices-{width}x{height}-{browser}.png")


def test_defaults_numbers_match_core(page, site):
    """FR-28: once the engine is ready, the numbers under the drawing are the core's numbers
    text for the defaults, verbatim: the same labels and values in the same order, one
    per line. There are no problems, and the drawing is not greyed."""
    open_ready(page, site)
    assert page.locator("#numbers").text_content() == core_text(defaults())
    expect(page.locator("#problems")).to_be_hidden()
    expect(page.locator("#drawing")).not_to_have_class(re.compile(r"\bstale\b"))
    expect(page.locator("#view-side svg")).to_be_visible()
    expect_downloads(page, enabled=True)
    screenshot(page, "default-frame")


def test_typing_updates_numbers_and_drawing(page, site):
    """FR-27, FR-28: typing 74.50 into Seat tube angle updates the numbers to the core's for
    those values, and the Side tab shows the core's side view SVG for them, compared element
    by element (name, attributes rounded to 0.001, text), since browsers re-serialise SVG."""
    open_ready(page, site)
    values = {**defaults(), "seat_angle": 74.5}
    retype(field(page, SEAT_ANGLE), "74.50")
    wait_text(page, "#numbers", core_text(values))
    expect(field(page, SEAT_ANGLE)).to_have_value("74.50")
    assert dom_items(page.locator("#view-side svg")) == svg_items(core_side_svg(values))


def test_invalid_shows_problems_and_disables_downloads(page, site):
    """FR-28, FR-5, FR-30: Head tube angle 95 shows the core's problem text in red above the
    numbers, the last valid drawing stays but greyed (.stale), and PDF, STL and Save are
    disabled. A valid value again clears all three."""
    open_ready(page, site)
    expect_downloads(page, enabled=True)
    drawing = page.locator("#drawing")
    side = page.locator("#view-side svg")
    before = dom_items(side)
    retype(field(page, HEAD_ANGLE), "95")
    wait_text(page, "#problems", core_text({**defaults(), "head_angle": 95.0}))
    expect(page.locator("#problems")).to_be_visible()
    expect(drawing).to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=False)
    assert dom_items(side) == before, "the last valid drawing stays"
    assert page.locator("#numbers").text_content() == core_text(defaults())
    screenshot(page, "invalid-input")
    retype(field(page, HEAD_ANGLE), "72.00")
    expect(page.locator("#problems")).to_be_hidden()
    expect(drawing).not_to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=True)


def test_non_number_text(page, site):
    """FR-27: "abc", an empty field and "73,5" in Seat tube angle each reach the core as typed
    and show the core's type problem, in the core's words; no JavaScript message. The empty
    field is not taken as 0."""
    open_ready(page, site)
    as_zero = core_text({**defaults(), "seat_angle": 0.0})
    for text in ("abc", "", "73,5"):
        expected = core_type_problem({**defaults(), "seat_angle": text})
        assert "expected a finite number" in expected and expected != as_zero
        retype(field(page, SEAT_ANGLE), text)
        expect(field(page, SEAT_ANGLE)).to_have_value(text)
        wait_text(page, "#problems", expected)
        expect_downloads(page, enabled=False)


def test_non_finite_number_text(page, site):
    """FR-27: "1e999" looks like a number but is not a finite one, so it reaches the core as
    the text typed, and the core's type problem shows (JSON has no infinity)."""
    open_ready(page, site)
    expected = core_type_problem({**defaults(), "seat_angle": "1e999"})
    assert "expected a finite number, got '1e999'" in expected
    retype(field(page, SEAT_ANGLE), "1e999")
    wait_text(page, "#problems", expected)
    expect_downloads(page, enabled=False)


# The bridge, slowed: each update takes 1 s more, far longer than the gap between typed
# values, so updates queue in the worker (where a waiting one is superseded) while one runs.
SLOW_UPDATE = """    import time as _t
    _t.sleep(1.0)
"""
# Records each update the page applies: the id it shows and the numbers text.
RECORD_UPDATES = """() => {
  window.__applied = [];
  const drawing = document.getElementById('drawing');
  new MutationObserver(() => window.__applied.push(
    [Number(drawing.dataset.updateId), document.getElementById('numbers').textContent]))
    .observe(drawing, {attributes: true, attributeFilter: ['data-update-id']});
}"""


def test_rapid_typing_last_wins(page, site):
    """FR-28: the drawing and numbers follow the newest values; an older or superseded reply
    is never shown. Five values typed in quick succession while updates are on their way
    (each update slowed by 1 s). The numbers end at the last value's, the update ids the
    page applies only increase, each applied text is one of the typed values', and for 1 s
    afterwards no older result replaces the last."""
    serve_bridge(page, SLOW_UPDATE)
    open_ready(page, site)
    page.evaluate(RECORD_UPDATES)
    typed = ["74.10", "74.20", "74.30", "74.40", "74.50"]
    texts = [core_text({**defaults(), "seat_angle": float(t)}) for t in typed]
    assert len(set(texts)) == len(texts)
    seat = field(page, SEAT_ANGLE)
    for text in typed:
        retype(seat, text)
        page.wait_for_timeout(200)  # past the 150 ms debounce: each value is sent
    wait_text(page, "#numbers", texts[-1])
    page.wait_for_timeout(1000)
    applied = page.evaluate("window.__applied")
    ids = [i for i, _ in applied]
    assert ids == sorted(set(ids)), f"ids not increasing: {ids}"
    assert all(text in texts for _, text in applied)
    assert applied[-1][1] == texts[-1]
    assert len(applied) < len(typed), "some updates were superseded, not shown"
    assert page.locator("#numbers").text_content() == texts[-1]


def test_both_layouts(page, site):
    """FR-27, FR-28: choosing Hellenic in Layout changes the numbers to the core's Hellenic
    numbers; Diamond brings the diamond numbers back."""
    open_ready(page, site)
    hellenic = core_text({**defaults(), "layout": "hellenic"})
    assert hellenic != core_text(defaults())
    layout = field(page, "Layout")
    layout.select_option(label="Hellenic")
    wait_text(page, "#numbers", hellenic)
    layout.select_option(label="Diamond")
    wait_text(page, "#numbers", core_text(defaults()))


@pytest.mark.parametrize("tab, key", [("Chainstays", "chainstays"), ("Seat stays", "seatstays")])
def test_stay_tabs(page, site, tab, key):
    """FR-28: the Chainstays and Seat stays tabs show the core's SVG for them: its data-tag
    groups (one per view) and every element, compared as in the Side test."""
    open_ready(page, site)
    page.get_by_role("tab", name=tab).click()
    expect(page.get_by_role("tab", name=tab)).to_have_attribute("aria-selected", "true")
    svg = page.locator(f"#view-{key} svg")
    expect(svg).to_be_visible()
    expect(page.locator("#view-side")).to_be_hidden()
    expected = core_tab_svg(defaults(), key)
    tags = [e.get("data-tag") for e in ET.fromstring(expected).iter() if e.get("data-tag")]
    assert tags and svg.evaluate(
        "(s) => [...s.querySelectorAll('[data-tag]')].map((g) => g.dataset.tag)") == tags
    assert dom_items(svg) == svg_items(expected)
    screenshot(page, f"{key}-tab")


TAB_ORDER = [("Side", "side"), ("Chainstays", "chainstays"), ("Seat stays", "seatstays"),
             ("3D", "3d")]  # FR-28: the tabs in order, with their panels' ids
PANES = [f"#view-{key}" for _, key in TAB_ORDER]


def test_four_tabs_in_order(page, site):
    """FR-28: the drawing has four tabs, in order Side, Chainstays, Seat stays, 3D; each opens by
    a click and shows only its own panel."""
    open_ready(page, site)
    assert page.get_by_role("tab").all_text_contents() == [name for name, _ in TAB_ORDER]
    for name, key in reversed(TAB_ORDER):
        page.get_by_role("tab", name=name).click()
        expect(page.get_by_role("tab", name=name)).to_have_attribute("aria-selected", "true")
        for pane in PANES:
            if pane == f"#view-{key}":
                expect(page.locator(pane)).to_be_visible()
            else:
                expect(page.locator(pane)).to_be_hidden()


def test_tabs_open_by_the_arrow_keys(page, site):
    """FR-28: with a tab focused, the right arrow opens the next tab and the left arrow the
    previous one, wrapping round the four, and the opened tab has the focus."""
    open_ready(page, site)
    page.get_by_role("tab", name="Side").focus()
    for name, _ in TAB_ORDER[1:] + TAB_ORDER[:1]:  # Side -> ... -> 3D -> Side
        page.keyboard.press("ArrowRight")
        expect(page.get_by_role("tab", name=name)).to_have_attribute("aria-selected", "true")
        expect(page.get_by_role("tab", name=name)).to_be_focused()
    for name, key in reversed(TAB_ORDER):  # Side -> 3D -> Seat stays -> Chainstays -> Side
        page.keyboard.press("ArrowLeft")
        expect(page.get_by_role("tab", name=name)).to_have_attribute("aria-selected", "true")
        expect(page.get_by_role("tab", name=name)).to_be_focused()
        expect(page.locator(f"#view-{key}")).to_be_visible()


def test_drawing_pane_size(page, site):
    """FR-28 (the whole-drawing view's fit): at 1280 x 720 each drawing tab's pane is the size
    the fit estimate (tests/fit.py, PANEL: 854 x 410, the smaller of Chromium's 411.6 and Firefox's
    410.4) is made for, within 2 px."""
    from fit import PANEL
    page.set_viewport_size({"width": 1280, "height": 720})
    open_ready(page, site)
    for name, key in TAB_ORDER[:3]:
        page.get_by_role("tab", name=name).click()
        box = page.locator(f"#view-{key}").bounding_box()
        assert (box["width"], box["height"]) == pytest.approx(PANEL, abs=2.0), name


VIEWBOX = "(s) => s.getAttribute('viewBox')"
TO_USER = """(s, [x, y]) => {
  const p = new DOMPoint(x, y).matrixTransform(s.getScreenCTM().inverse());
  return [p.x, p.y];
}"""


def _box(text: str) -> list[float]:
    return [float(v) for v in text.split()]


def test_zoom_pan_reset_view(page, site):
    """FR-28: the views zoom and pan. The wheel zooms about the pointer (the drawing point
    under it stays put), dragging moves the drawing with the pointer, and Reset view restores the
    whole view."""
    open_ready(page, site)
    svg = page.locator("#view-side svg")
    fit = svg.evaluate(VIEWBOX)
    area = svg.bounding_box()
    # Whole pixels: a wheel event carries integer coordinates, so a fractional pointer would
    # differ from the one the page sees by up to half a pixel, about 0.8 mm here.
    x = round(area["x"] + area["width"] * 0.3)
    y = round(area["y"] + area["height"] * 0.6)
    under = svg.evaluate(TO_USER, [x, y])
    page.mouse.move(x, y)
    page.mouse.wheel(0, -300)
    expect(svg).not_to_have_attribute("viewBox", fit)
    zoomed = _box(svg.evaluate(VIEWBOX))
    assert zoomed[2] < _box(fit)[2] and zoomed[3] < _box(fit)[3]
    assert svg.evaluate(TO_USER, [x, y]) == pytest.approx(under, abs=0.5)

    page.mouse.down()
    page.mouse.move(x + 120, y + 40, steps=5)
    page.mouse.up()
    assert svg.evaluate(TO_USER, [x + 120, y + 40]) == pytest.approx(under, abs=0.5)
    assert _box(svg.evaluate(VIEWBOX))[2:] == pytest.approx(zoomed[2:])

    page.get_by_role("button", name="Reset view").click()
    expect(svg).to_have_attribute("viewBox", fit)


@pytest.mark.parametrize("tab", list(TABS))
def test_reset_view_button(page, site, tab):
    """FR-28: the view-reset button reads "Reset view" ("fit" means rider fit in bike CAD),
    its tooltip is "Show the whole drawing", and a click after a zoom restores the drawing's
    first view exactly."""
    open_ready(page, site)
    page.get_by_role("tab", name=tab).click()
    button = page.get_by_role("button", name="Reset view")
    expect(button).to_have_text("Reset view")
    expect(button).to_have_attribute("title", "Show the whole drawing")
    # Only the view controls: the planned fit-first input mode may use the word "Fit".
    expect(page.locator(".view-bar").get_by_role("button", name="Fit")).to_have_count(0)
    svg = page.locator(f"#view-{TABS[tab]} svg")
    whole = svg.evaluate(VIEWBOX)
    area = svg.bounding_box()
    page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
    page.mouse.wheel(0, -300)
    expect(svg).not_to_have_attribute("viewBox", whole)
    button.click()
    expect(svg).to_have_attribute("viewBox", whole)


# A test double for the Side view's screen matrix: the browser's answer for a view that is not
# rendered (null), or a fault (it throws once, then the real method answers again, so a later
# relabel, as when the error box changes the pane's size, does not throw a second time).
NO_SCREEN = "(s) => { s.getScreenCTM = () => null; }"
CTM_FAULT = """(s) => {
  s.getScreenCTM = () => {
    delete s.getScreenCTM;
    throw new Error('a fault planted by the test');
  };
}"""


def test_zoom_and_pan_need_a_rendered_view(page, site):
    """FR-28, FR-32: a view with no screen matrix (the browser's answer while it is not
    rendered) is neither zoomed nor panned, and that is no error: the wheel and a drag leave
    its viewBox as it was, and no "Internal error" or console error appears."""
    open_ready(page, site)
    svg = page.locator("#view-side svg")
    fit = svg.evaluate(VIEWBOX)
    area = svg.bounding_box()
    x, y = area["x"] + area["width"] / 2, area["y"] + area["height"] / 2
    svg.evaluate(NO_SCREEN)
    page.mouse.move(x, y)
    page.mouse.wheel(0, -300)
    page.mouse.down()
    page.mouse.move(x + 120, y + 40, steps=5)
    page.mouse.up()
    page.wait_for_timeout(500)
    assert svg.evaluate(VIEWBOX) == fit
    expect(page.locator("#internal-error")).to_be_hidden()


def expect_page_error(page, console, detail: str) -> None:
    """ "Internal error" shows with `detail` under Details, and the frame's state is as it
    was: valid, not greyed, the downloads enabled. The error is in the console too, with its
    stack, as the page logs it."""
    error = page.locator("#internal-error")
    expect(error).to_be_visible()
    expect(error).to_contain_text("Internal error")
    error.get_by_text("Details").click()
    expect(page.locator("#internal-error-detail")).to_contain_text(detail)
    expect(page.locator("#drawing")).not_to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=True)
    logged = [text for text, _ in console.errors if detail in text]
    assert len(logged) == 1 and "\n" in logged[0], console.errors  # the message, then the stack


def test_error_in_event_handler_shown(page, site, console):
    """FR-32: an error no handler catches, here thrown while the wheel zooms the Side view,
    is never only in the console: it shows as "Internal error" with the cause under Details,
    and leaves the frame's state as it was. It stays in the console as well, for developers
    and for this suite, which fails on any console error a test did not allow. The next
    change to the form clears it."""
    console.allow(r"a fault planted by the test")
    open_ready(page, site)
    svg = page.locator("#view-side svg")
    area = svg.bounding_box()
    svg.evaluate(CTM_FAULT)
    page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
    page.mouse.wheel(0, -300)
    expect_page_error(page, console, "Error: a fault planted by the test")
    retype(field(page, SEAT_ANGLE), "74.50")
    expect(page.locator("#internal-error")).to_be_hidden()
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))


def test_unhandled_rejection_shown(page, site, console):
    """FR-32: a promise rejection no handler catches is never only in the console: it shows
    as "Internal error" with the cause under Details, and leaves the frame's state as it
    was. It stays in the console as well."""
    console.allow(r"a rejection planted by the test")
    open_ready(page, site)
    page.evaluate("() => { Promise.reject(new Error('a rejection planted by the test')); }")
    expect_page_error(page, console, "Error: a rejection planted by the test")


# Each line's look on screen: its attributes (mm) and what the browser computes from them.
LINE_LOOK = """([svg, outlineMm]) => [svg.querySelector(`[stroke-width="${outlineMm}"]`),
                                  svg.querySelector('[stroke-dasharray]')].map((e) => {
  const style = getComputedStyle(e);
  return {width: e.getAttribute('stroke-width'), dashes: e.getAttribute('stroke-dasharray'),
          shownWidth: style.strokeWidth, shownDashes: style.strokeDasharray,
          effect: style.vectorEffect};
})"""


def _px(text: str) -> list[float]:
    return [float(v) for v in re.findall(r"[-\d.]+", text)]


def test_line_weights(page, site):
    """FR-28 (with FR-21's line widths): on screen each line is 4 px per mm of its PDF width,
    and the centre line's dashes are scaled alike, with non-scaling strokes, so they stay the
    same when zoomed. The SVG itself keeps the PDF's mm values."""
    open_ready(page, site)
    svg = page.locator("#view-side svg")
    outline_mm, centre = _num(WIDTHS_MM["outline"]), DASHES_MM["centre"]

    def check_look():
        outline, centre_line = page.evaluate(LINE_LOOK, [svg.element_handle(), outline_mm])
        assert outline["width"] == outline_mm
        assert outline["effect"] == centre_line["effect"] == "non-scaling-stroke"
        assert _px(outline["shownWidth"]) == pytest.approx([WIDTHS_MM["outline"] * 4])
        assert centre_line["dashes"] == " ".join(_num(d) for d in centre)
        assert _px(centre_line["shownDashes"]) == pytest.approx([d * 4 for d in centre])
        assert _px(centre_line["shownWidth"]) == pytest.approx([WIDTHS_MM["centre"] * 4])

    check_look()
    fit = svg.evaluate(VIEWBOX)
    area = svg.bounding_box()
    page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
    page.mouse.wheel(0, -600)
    expect(svg).not_to_have_attribute("viewBox", fit)
    check_look()


def test_form_usable_before_ready(page, site):
    """FR-32: the form is usable at once. With the engine's data held back for 5 s, the inputs
    exist and take real typing while the pane says "Loading the engine…" (the engine, not
    only the 3D view, since the drawings, numbers and files all need it); once the engine is
    ready, the numbers are the core's for what was typed."""
    held = []
    page.route(DATA, lambda route: held.append((time.monotonic(), route)))
    page.goto(site)
    seat = field(page, SEAT_ANGLE)
    retype(seat, "74.50")
    expect(seat).to_have_value("74.50")
    expect(page.locator("body")).to_have_attribute("data-engine", "loading")
    expect(page.get_by_text(LOADING, exact=True)).to_be_visible()
    deadline = time.monotonic() + 30
    while not held and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert held, "the engine never asked for its data"
    since, route = held[0]
    page.wait_for_timeout(max(0.0, 5 - (time.monotonic() - since)) * 1000)
    expect(page.locator("body")).to_have_attribute("data-engine", "loading")
    for _, r in held:
        r.continue_()
    page.unroute(DATA)
    wait_ready(page)
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))


# The bridge with faults, by design name: "boom" raises inside the bridge (`call` answers with
# the traceback); "malformed" answers an update without its problems and drawings; "warned
# problems" answers with problems and warnings both, though only a valid frame has warnings;
# "error with warnings" and "error with problems" answer a failed update that carries more
# than its error; "crash" aborts the engine itself, as a fatal engine error would.
FAULTS = """    if req["values"].get("design_name") == "boom":
        raise RuntimeError("a fault planted by the test")
    if req["values"].get("design_name") == "malformed":
        return {"ok": True, "numbers_text": "a reply without problems"}
    if req["values"].get("design_name") == "warned problems":
        return {"ok": True, "numbers_text": "x", "problems": ["p"], "warnings": ["w"],
                "side_svg": None, "chainstays_svg": None,
                "seatstays_svg": None}
    if req["values"].get("design_name") == "error with warnings":
        return {"ok": False, "error": "a planted error", "warnings": ["w"]}
    if req["values"].get("design_name") == "error with problems":
        return {"ok": False, "error": "a planted error", "problems": ["p"]}
    if req["values"].get("design_name") == "crash":
        import os as _os
        _os.abort()
"""


def expect_internal_error(page, detail: str) -> None:
    """ "Internal error" shows, its Details toggle holds `detail`, the drawing is greyed and the
    downloads are disabled."""
    error = page.locator("#internal-error")
    expect(error).to_be_visible()
    expect(error).to_contain_text("Internal error")
    error.get_by_text("Details").click()
    expect(page.locator("#internal-error-detail")).to_contain_text(detail)
    expect(page.locator("#drawing")).to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=False)


MALFORMED = "The engine's update reply is malformed"


@pytest.mark.parametrize("name, detail", [
    ("boom", "RuntimeError: a fault planted by the test"),
    ("malformed", MALFORMED),
    ("warned problems", MALFORMED),
    ("error with warnings", MALFORMED),
    ("error with problems", MALFORMED),
], ids=["bridge-traceback", "malformed-reply", "problems-and-warnings", "error-with-warnings",
        "error-with-problems"])
def test_internal_error_shown(page, site, name, detail):
    """FR-32: errors are never swallowed. A traceback from the bridge, and an update reply the
    page cannot show, each show as "Internal error" with a Details toggle holding the cause;
    the drawing is greyed and the downloads are disabled. The next good update clears it.
    Malformed replies: one without its problems and drawings; one with problems and warnings
    both (FR-5: only a valid frame has warnings, so they would be dropped unseen); and a
    failed update that carries warnings or problems besides its error (the bridge's failed
    reply is {id, ok: false, error} and nothing else)."""
    serve_bridge(page, FAULTS)
    open_ready(page, site)
    error = page.locator("#internal-error")
    expect(error).to_be_hidden()
    design_name = field(page, "Design name")
    retype(design_name, name)
    expect_internal_error(page, detail)
    retype(design_name, "fine")
    expect(error).to_be_hidden()
    expect(page.locator("#drawing")).not_to_have_class(re.compile(r"\bstale\b"))
    expect_downloads(page, enabled=True)


# The worker, changed to answer every request twice: the second time for request -1, which
# the page never made.
WORKER = "**/worker.js"
REPLY = "  post({type: 'reply', reply});\n}"
TWICE = "  post({type: 'reply', reply});\n  post({type: 'reply', reply: {...reply, id: -1}});\n}"


def _worker_answering_twice(route):
    response = route.fetch()
    text = response.text()
    if text.count(REPLY) != 1:
        route.fulfill(status=500, body="test: the worker's reply line was not found")
        return
    route.fulfill(response=response, body=text.replace(REPLY, TWICE))


def test_unasked_reply_shows_internal_error(page, site):
    """FR-32: errors are never swallowed. A message from the engine the page cannot handle
    (a reply to a request it never made) shows as "Internal error" with the cause under
    Details, not only in the console."""
    page.route(WORKER, _worker_answering_twice)
    page.goto(site)
    wait_ready(page)
    expect_internal_error(page, "The engine answered request -1, which is not waiting.")


def test_engine_crash_after_ready(page, site):
    """FR-32: the engine stopping after it was ready says "The engine stopped unexpectedly",
    not "could not load", with Retry. The update it was running counts as failed: the page is
    not left busy, and the downloads are disabled. Values typed meanwhile are sent as soon as
    the engine is ready again after Retry."""
    serve_bridge(page, FAULTS)
    open_ready(page, site)
    retype(field(page, "Design name"), "crash")
    expect(page.locator("body")).to_have_attribute("data-engine", "failed", timeout=60_000)
    expect(page.get_by_text(CRASHED)).to_be_visible()
    expect(page.get_by_text(LOAD_FAILED)).to_be_hidden()
    expect(page.get_by_role("button", name="Retry")).to_be_visible()
    expect(page.locator("#engine-error")).to_contain_text("The engine stopped")
    expect(page.locator("#drawing")).not_to_have_attribute("aria-busy", "true")
    expect_downloads(page, enabled=False)
    screenshot(page, "engine-crashed")
    retype(field(page, SEAT_ANGLE), "74.50")
    page.unroute(BRIDGE)
    page.get_by_role("button", name="Retry").click()
    wait_ready(page)
    wait_text(page, "#numbers", core_text({**defaults(), "seat_angle": 74.5}))
    expect(page.get_by_text(CRASHED)).to_be_hidden()
    expect_downloads(page, enabled=True)


# Designs whose drawing had a shorter pane when what shows below it grew (FR-28): none, a
# wrap-around (a longer numbers table), one warning, two warnings.
PANE_CASES = {"defaults": {}, "wrap-around": {"ss_top_style": "wraparound"},
              "one warning": {"ss_top_style": "butted", "ss_overlap": 12.0},
              "two warnings": dict(chainstay_bend1_pos=200.0, chainstay_bend1_offset=30.0,
                                   chainstay_bend1_radius=50.0, chainstay_bend2_pos=230.0,
                                   chainstay_bend2_offset=8.0, chainstay_bend2_radius=50.0)}


@pytest.mark.parametrize("changes", PANE_CASES.values(), ids=PANE_CASES.keys())
def test_drawing_keeps_its_size(page, site, changes):
    """FR-28: the drawing pane's size does not depend on the note, warnings, problems or numbers
    below it: at 1280 x 720 it is PANEL (within 1 px; 2 in Firefox) on every drawing tab, a
    warning box shows right under the drawing, and the numbers are reachable by scrolling the
    drawing column."""
    from fit import PANEL
    page.set_viewport_size({"width": 1280, "height": 720})
    open_ready(page, site)
    values = {**defaults(), **changes}
    for name, value in changes.items():
        control = page.locator(f'#inputs [name="{name}"]')
        control.evaluate("(e) => { const d = e.closest('details'); if (d) d.open = true; }")
        if control.evaluate("(e) => e.tagName") == "SELECT":
            control.select_option(value)
        else:
            retype(control, f"{value:.2f}")
    wait_text(page, "#numbers", core_text(values))
    warned = len(check(values)[0].warnings) > 0
    for name, key in TAB_ORDER[:3]:
        page.get_by_role("tab", name=name).click()
        box = page.locator(f"#view-{key}").bounding_box()
        assert (box["width"], box["height"]) == pytest.approx(PANEL, abs=2.0), name
    if warned:
        page.locator("#warnings").scroll_into_view_if_needed()
        expect(page.locator("#warnings")).to_be_in_viewport()
    page.locator("#numbers").scroll_into_view_if_needed()
    expect(page.locator("#numbers")).to_be_in_viewport()
