# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Drawing labels on screen (PRD FR-28, with FR-30 for the PDF).

On screen every label of the Side, Chainstays and Seat stays drawings is shown at least 9 px tall, and at its
true size (3.5 mm, FR-21) once that is larger; each label grows about its own anchor point.
The SVG's own text attributes and the PDF stay as the core writes them.

A label's size on screen is its effective font size (the browser's computed `font-size`, in
the drawing's mm) times its scale on screen (`getScreenCTM()`). Its true size on screen is its
`font-size` attribute times the drawing's pixels per mm. The rectangle the browser reports
for SVG text is not used: Firefox makes it much taller than the font.
"""

import math
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/: pdf_tools

import pdf_tools
from conftest import (core_text, download, field, open_ready, retype, screenshot, serve_bridge,
                      wait_text)
from fit import BENT, WRAPS
from fit import CASES as FIT_CASES
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect
from test_form import VIEWBOX, core_tab_svg
from test_rear_page import STAY_TOPS
from test_side_page import dimension_of
from test_strip_label import clearance

from sabcad.drawing.sheet import make_pdf
from sabcad.params import PARAMS, defaults
from sabcad.validate import check

REAR_DROPOUTS = next(p for p in PARAMS if p.name == "rear_dropout").choices
TABS = {"side": "Side", "chainstays": "Chainstays", "seatstays": "Seat stays"}  # FR-28: key -> name

pytestmark = pytest.mark.web

MIN_PX = 9.0  # FR-28: the smallest label height on screen
CHAINSTAY = "Chainstay length (mm)"

# Every label of a drawing: its true size and its size as shown, in screen pixels.
LABELS = """(svg) => {
  const ctm = svg.getScreenCTM();
  const pxPerMm = Math.hypot(ctm.a, ctm.b);
  return [...svg.querySelectorAll('text')].map((t) => {
    const m = t.getScreenCTM();
    const mm = Number(t.getAttribute('font-size'));
    return {text: t.textContent, pxPerMm, truePx: mm * pxPerMm,
            shownPx: Math.hypot(m.c, m.d) * parseFloat(getComputedStyle(t).fontSize)};
  });
}"""

# Every label's anchor point, in the drawing's mm: where its text is laid out from, by its
# text-anchor (the start of its first character, the end of its last, or the middle of the
# two), on its baseline.
ANCHORS = """(svg) => {
  const toDrawing = svg.getScreenCTM().inverse();
  return [...svg.querySelectorAll('text')].map((t) => {
    const first = t.getStartPositionOfChar(0);
    const last = t.getEndPositionOfChar(t.getNumberOfChars() - 1);
    const x = {start: first.x, middle: (first.x + last.x) / 2, end: last.x}[
      getComputedStyle(t).textAnchor];
    const p = new DOMPoint(x, first.y).matrixTransform(t.getScreenCTM())
      .matrixTransform(toDrawing);
    return [p.x, p.y];
  });
}"""

# Every label's box as shown, in the View's own mm (y up: the drawing's group flips the
# SVG's y): along its baseline from the start of its first character to the end of its last,
# and from 0.25 x its shown font size below the baseline to 1 x above it, as the core's text
# box (primitives.item_points); glyphs rise towards -y in the text's own space. `base` is the
# baseline itself.
BOXES = """(svg) => {
  const toDrawing = svg.getScreenCTM().inverse();
  return [...svg.querySelectorAll('text')].map((t) => {
    const m = toDrawing.multiply(t.getScreenCTM());
    const f = parseFloat(getComputedStyle(t).fontSize);
    const a = t.getStartPositionOfChar(0);
    const b = t.getEndPositionOfChar(t.getNumberOfChars() - 1);
    const at = (p, rise) => {
      const q = new DOMPoint(p.x, p.y - rise * f).matrixTransform(m);
      return [q.x, -q.y];
    };
    return {text: t.textContent, tag: t.parentNode.getAttribute('data-tag'),
            base: [at(a, 0), at(b, 0)], box: [at(a, -0.25), at(b, -0.25), at(b, 1), at(a, 1)]};
  });
}"""

# Every label's attributes and text, as the page holds them.
TEXT_ELEMENTS = """(svg) => [...svg.querySelectorAll('text')].map((t) => [
  Object.fromEntries([...t.attributes].map((a) => [a.name, a.value])), t.textContent])"""


def core_texts(markup: str) -> list:
    """Every label's attributes and text, as `view_svg` wrote them."""
    return [[dict(e.attrib), e.text or ""]
            for e in ET.fromstring(markup).iter("{http://www.w3.org/2000/svg}text")]


def expected_px(label: dict) -> float:
    """FR-28: the label's height on screen, its true size but never below MIN_PX."""
    return max(label["truePx"], MIN_PX)


# The scale (px per drawing mm) below which the 9 px floor binds: a 3.5 mm label is 9 px.
FLOOR_SCALE = MIN_PX / 3.5


def size_tolerance(label: dict) -> float:
    """How far (px) a label's shown size may be from the size the page sets: 0.01, or more
    in Firefox. Firefox holds a computed font size as a whole number of 1/60 user units (its
    app units), so the size shown is off by up to half of one times the pixels per drawing
    mm. That is capped at FLOOR_SCALE, where the floor stops binding: at most
    (9 / 3.5) * 0.5 / 60 = 0.0214 px."""
    return max(0.01, min(label["pxPerMm"], FLOOR_SCALE) * 0.5 / 60)


def settled_labels(svg, timeout_s: float = 5.0) -> list[dict]:
    """The labels once each shows at its expected size, or as they are after `timeout_s`; the
    caller's assertions say what is wrong. A view changed by a resize is redrawn a moment
    later, not at once."""
    deadline = time.monotonic() + timeout_s
    while True:
        labels = svg.evaluate(LABELS)
        if (labels and all(abs(l["shownPx"] - expected_px(l)) < size_tolerance(l)
                           for l in labels)
                or time.monotonic() > deadline):
            return labels
        svg.page.wait_for_timeout(50)


def assert_readable_at_whole_view(svg) -> float:
    """At the whole-drawing view every label's true size is below MIN_PX and it is shown at
    MIN_PX. Returns the drawing's pixels per mm."""
    labels = settled_labels(svg)
    assert labels, "the drawing has labels"
    for label in labels:
        assert label["truePx"] < MIN_PX, f"{label['text']!r} is readable unscaled at the whole-drawing view"
        assert MIN_PX - size_tolerance(label) <= label["shownPx"] <= MIN_PX + 0.5, label
    return labels[0]["pxPerMm"]


def zoom_in(page, svg, until_px: float, about: str | None = None) -> list[dict]:
    """Wheel-zoom in until the labels' true size is at least `until_px`; return the labels
    then. The zoom is about the label starting with `about`, or the drawing's center."""
    area = (svg.locator("text", has_text=re.compile(f"^{re.escape(about)}")).bounding_box()
            if about else svg.bounding_box())
    page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
    for _ in range(12):
        labels = svg.evaluate(LABELS)
        if labels[0]["truePx"] >= until_px:
            return settled_labels(svg)
        before = svg.evaluate(VIEWBOX)
        page.mouse.wheel(0, -300)
        expect(svg).not_to_have_attribute("viewBox", before)
    pytest.fail(f"the labels' true size never reached {until_px} px")


def show_tab(page, key: str):
    """Open the drawing tab `key` ("side", "chainstays" or "seatstays"); its SVG."""
    page.get_by_role("tab", name=TABS[key]).click()
    svg = page.locator(f"#view-{key} svg")
    expect(svg).to_be_visible()
    return svg


def show_side(page):
    return show_tab(page, "side")


def test_labels_readable_at_whole_view(page, site):
    """FR-28: at the whole-drawing view (Reset view) every label of the Side, Chainstays and Seat
    stays drawings is shown 9 px tall, though its true 3.5 mm is smaller on screen. This holds
    for the first drawing, on opening a tab, after the pane is resized, after a zoom and Reset
    view, and for a new drawing of another size, in the tab shown and in the ones hidden
    meanwhile."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    assert_readable_at_whole_view(side)
    screenshot(page, "labels-whole-view-side")
    chains = show_tab(page, "chainstays")
    wide = assert_readable_at_whole_view(chains)
    screenshot(page, "labels-whole-view-chainstays")
    screenshot_seats = show_tab(page, "seatstays")
    assert_readable_at_whole_view(screenshot_seats)
    screenshot(page, "labels-whole-view-seatstays")
    rear = show_tab(page, "chainstays")

    page.set_viewport_size({"width": 1000, "height": 640})
    narrow = assert_readable_at_whole_view(rear)
    assert narrow < wide * 0.95, "the smaller pane shows the drawing smaller"

    fit = rear.evaluate(VIEWBOX)
    zoom_in(page, rear, until_px=MIN_PX * 1.5)
    page.get_by_role("button", name="Reset view").click()
    expect(rear).to_have_attribute("viewBox", fit)
    assert assert_readable_at_whole_view(rear) == pytest.approx(narrow)

    retype(field(page, CHAINSTAY), "600.00")
    wait_text(page, "#numbers", core_text({**defaults(), "chainstay_length": 600.0}))
    expect(rear).not_to_have_attribute("viewBox", fit)
    assert assert_readable_at_whole_view(rear) < narrow * 0.95, "the longer chainstay is drawn smaller"
    assert_readable_at_whole_view(show_side(page))
    assert_readable_at_whole_view(show_tab(page, "seatstays"))


def test_labels_true_size_when_zoomed(page, site):
    """FR-28: zoomed in until a label's true 3.5 mm is more than 9 px on screen, every label
    shows at its true size (within 0.5 px). A trackpad pinch (a wheel with Ctrl) back out to
    where 3.5 mm is under 9 px shows them at 9 px again."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    labels = zoom_in(page, side, until_px=MIN_PX * 1.25,
                     about=f"{defaults()['seat_angle']:.1f}°")  # the seat angle
    for label in labels:
        assert label["truePx"] > MIN_PX
        assert label["shownPx"] == pytest.approx(label["truePx"], abs=0.5), label
    screenshot(page, "labels-zoomed")

    for _ in range(10):  # pinch out until 3.5 mm is under 9 px (one pinch is a fixed step)
        before = side.evaluate(VIEWBOX)
        page.keyboard.down("Control")
        page.mouse.wheel(0, 50)
        page.keyboard.up("Control")
        expect(side).not_to_have_attribute("viewBox", before)
        if side.evaluate(LABELS)[0]["truePx"] < MIN_PX:
            break
    labels = settled_labels(side)
    for label in labels:
        assert label["truePx"] < MIN_PX, "the pinch zoomed out below the true size"
        assert label["shownPx"] == pytest.approx(MIN_PX, abs=size_tolerance(label)), label


@pytest.mark.parametrize("view", TABS)
def test_label_anchor_fixed(page, site, view):
    """FR-28: each label is scaled about its own anchor point. Its anchor (by its
    text-anchor: start, middle or end, on its baseline, turned with the text: FR-18) is at
    the same place on the drawing, within 1 screen pixel, when shown enlarged at the whole-drawing view and when
    shown at its true size."""
    open_ready(page, site)
    svg = show_tab(page, view)
    settled_labels(svg)
    assert svg.evaluate("(s) => [...s.querySelectorAll('text')].some("
                        "(t) => /rotate/.test(t.getAttribute('transform')))"), "turned labels"
    enlarged = svg.evaluate(LABELS)
    assert all(l["shownPx"] > l["truePx"] * 1.5 for l in enlarged), "labels enlarged at the whole-drawing view"
    at_fit = svg.evaluate(ANCHORS)
    true_size = zoom_in(page, svg, until_px=MIN_PX * 1.25)
    assert all(l["shownPx"] == pytest.approx(l["truePx"], abs=0.5) for l in true_size)
    one_px = 1 / true_size[0]["pxPerMm"]  # 1 screen pixel, in mm, zoomed in
    for label, before, after in zip(enlarged, at_fit, svg.evaluate(ANCHORS)):
        assert after == pytest.approx(before, abs=one_px), label["text"]


@pytest.mark.parametrize("view", TABS)
def test_svg_text_attributes_unchanged(page, site, view):
    """FR-28: while the labels are shown enlarged on screen, and after a zoom, every label in
    the page's SVG has the attributes (`font-size` in mm, `x`, `y` and the rest) and text that
    `view_svg` wrote: only the display changes."""
    open_ready(page, site)
    svg, expected = show_tab(page, view), core_texts(core_tab_svg(defaults(), view))
    assert expected and all(e[0]["font-size"] for e in expected)
    labels = settled_labels(svg)
    assert all(l["shownPx"] > l["truePx"] * 1.5 for l in labels), "labels enlarged at the whole-drawing view"
    assert svg.evaluate(TEXT_ELEMENTS) == expected
    zoom_in(page, svg, until_px=MIN_PX * 0.6)
    assert svg.evaluate(TEXT_ELEMENTS) == expected


DEFAULT_WINDOW = {"width": 1280, "height": 720}  # FR-28: the margin holds from this size up


def enter(page, values: dict) -> None:
    """Choose or type, as a person would, each of the values that differs from the defaults;
    then wait for the core's numbers for them."""
    for name, value in values.items():
        if value != defaults()[name]:
            control = page.locator(f'#inputs [name="{name}"]')
            control.evaluate("(e) => { const d = e.closest('details'); if (d) d.open = true; }")
            if control.evaluate("(e) => e.tagName") == "SELECT":
                # A style may leave every number as it was, so wait for the update itself.
                before = page.locator("#drawing").get_attribute("data-update-id")
                control.select_option(value)
                page.wait_for_function(
                    "(id) => document.getElementById('drawing').dataset.updateId !== id",
                    arg=before)
            else:
                retype(control, f"{value:.2f}")
    wait_text(page, "#numbers", core_text(values))


def evaluate_settled(svg, script: str, attempts: int = 5):
    """`svg.evaluate(script)`. A drawing replaced a moment ago has elements with no layout yet,
    which the browser reports as an error: ask again after a short wait."""
    for attempt in range(attempts):
        try:
            return svg.evaluate(script)
        except PlaywrightError:
            if attempt == attempts - 1:
                raise
            svg.page.wait_for_timeout(200)


def boxes_of(svg) -> list:
    return evaluate_settled(svg, BOXES)


def at_fit(page, site, changes: dict | None = None, tabs=tuple(TABS)):
    """Each drawing tab in turn, at the whole-drawing view in the default window, once its labels
    are shown at 9 px: (tab key, the labels' boxes, the tab's SVG, the SVG as the core wrote
    it), for the defaults with `changes` entered in the form (once, for all the tabs asked)."""
    values = {**defaults(), **(changes or {})}
    open_ready(page, site)
    assert page.viewport_size == DEFAULT_WINDOW
    enter(page, values)
    for key in tabs:
        svg = show_tab(page, key)
        assert_readable_at_whole_view(svg)
        yield key, boxes_of(svg), svg, ET.fromstring(core_tab_svg(values, key))


# The section-8 cases of tests/fit.py (the defaults, B's bends on each layout and seat stay top,
# each rear dropout style, the bent design, the wrap-around designs and the crowded bends),
# each at the whole-drawing view of every drawing tab; and the seat stay tops of page 3 (FR-5a)
# on both layouts (tests/test_rear_page.py, STAY_TOPS), which change the Seat stays tab; and both
# ends "Not listed (cut to fit)" on both layouts.
AT_FIT = {name: {k: v for k, v in values.items() if v != defaults()[k]}
          for name, values in FIT_CASES.items()} | {
    f"{layout} {name}": dict(changes, layout=layout)
    for layout in ("diamond", "hellenic") for name, changes in STAY_TOPS.items()} | {
    f"{layout} both ends cut to fit": dict(rear_dropout="cut_to_fit", front_dropout="cut_to_fit",
                                           layout=layout)
    for layout in ("diamond", "hellenic")}


@pytest.mark.parametrize("changes", AT_FIT.values(), ids=AT_FIT.keys())
def test_labels_inside_view_at_fit(page, site, changes):
    """FR-28: at the whole-drawing view in a 1280 x 720 window, on each drawing tab, every
    label's box at its shown size (9 px), turned with its text, lies inside the drawing's
    viewBox: no label is clipped."""
    clipped = []
    for key, boxes, svg, _ in at_fit(page, site, changes):
        x0, y0, w, h = (float(v) for v in svg.evaluate(VIEWBOX).split())
        for label in boxes:
            for x, y in label["box"]:
                if not (x0 <= x <= x0 + w and -(y0 + h) <= y <= -y0):
                    clipped.append((key, label["text"], (round(x, 1), round(y, 1)),
                                    (x0, -(y0 + h), x0 + w, -y0)))
    assert clipped == []


@pytest.mark.parametrize("changes", AT_FIT.values(), ids=AT_FIT.keys())
def test_labels_clear_at_fit(page, site, changes):
    """FR-28, FR-18: at the whole-drawing view in a 1280 x 720 window, on each drawing tab,
    with the 9 px minimum in force, no two labels' boxes overlap: the stacked dropout
    spacings and O.L.D., the stays' lengths and lengths to tip, and the cap angle among them."""
    overlapping = []
    for key, boxes, _, _ in at_fit(page, site, changes):
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                if pdf_tools.overlap(a["box"], b["box"]):
                    overlapping.append((key, a["text"], b["text"]))
    assert overlapping == []


# Every line of the drawing as straight pieces, in the same coordinates as BOXES (the view's
# mm, y up): [the data-tags of its groups, outermost first, [[x, y], ...]] for each <line>,
# <polyline> and <polygon>, and each <path>, <circle> and <ellipse> (an arc) sampled about
# every 3 screen px along its length.
SEGMENTS = """(svg) => {
  const toDrawing = svg.getScreenCTM().inverse();
  const pxPerMm = Math.hypot(svg.getScreenCTM().a, svg.getScreenCTM().b);
  const at = (e, x, y) => {
    const q = new DOMPoint(x, y).matrixTransform(e.getScreenCTM()).matrixTransform(toDrawing);
    return [q.x, -q.y];
  };
  const tags = (e) => { const out = [];
    for (let g = e.parentNode; g && g !== svg; g = g.parentNode) {
      if (g.getAttribute && g.getAttribute('data-tag')) out.unshift(g.getAttribute('data-tag'));
    } return out; };
  const out = [];
  for (const e of svg.querySelectorAll('line, polyline, polygon, path, circle, ellipse')) {
    let points;
    if (e.localName === 'line') {
      points = [[e.x1.baseVal.value, e.y1.baseVal.value], [e.x2.baseVal.value, e.y2.baseVal.value]];
    } else if (e.localName === 'polyline' || e.localName === 'polygon') {
      points = [...e.points].map((p) => [p.x, p.y]);
      if (e.localName === 'polygon') points.push(points[0]);
    } else {
      const length = e.getTotalLength();
      const n = Math.max(8, Math.ceil(length * pxPerMm / 3));
      points = Array.from({length: n + 1}, (_, i) => {
        const p = e.getPointAtLength(length * i / n); return [p.x, p.y]; });
    }
    out.push([tags(e), points.map(([x, y]) => at(e, x, y))]);
  }
  return out;
}"""

# Every label's data-tags, as SEGMENTS gives a line's, in the order of BOXES.
LABEL_TAGS = """(svg) => [...svg.querySelectorAll('text')].map((t) => { const out = [];
  for (let g = t.parentNode; g && g !== svg; g = g.parentNode) {
    if (g.getAttribute && g.getAttribute('data-tag')) out.unshift(g.getAttribute('data-tag'));
  } return out; })"""

# The views of the stays: their true-length views (a straight stay's, a bent or wrapped stay's
# developed strip) and the along views (FR-19a).
STRIP_VIEWS = re.compile(r"^(seatstay|chainstay)(true|along)$")
STRIP_LABELS = {"side": 3, "chainstays": 4, "seatstays": 3}  # at least this many checked, by tab
STRIPS = {
    "defaults": {},
    "capped straight, cap 20": dict(ss_cap_angle=20.0),
    "capped bent, cap 0": BENT,
    "capped bent, cap 20": dict(BENT, ss_cap_angle=20.0),
    "butted straight": dict(ss_top_style="butted"),
    "butted bent": dict(BENT, ss_top_style="butted"),
    "wrap": dict(ss_top_style="wraparound"),
    "wrap, seat stay bent below": dict(ss_top_style="wraparound", seat_stay_bend1_offset=12.0),
}
CLEAR_PX = 2.0  # on screen, at device scale 1: every label's box from every line, no exemption


@pytest.mark.parametrize("changes", STRIPS.values(), ids=STRIPS.keys())
def test_every_strip_label_clear_of_every_line(page, site, changes):
    """FR-18, FR-28: at the whole-drawing view of the default 1280 x 720 window, on each drawing
    tab, with the labels enlarged to 9 px about their baselines, every label of the stays' views
    (the true-length views and the along views; capped, butted and wrap-around; straight, bent;
    cap angle 0 and 20; the defaults) has its ink box (the baseline up to the full size) at least
    2 screen px from every line and arc of the same view, those of its own dimension and its
    extension lines included: no exemption. The same check on the PDF's geometry is
    tests/test_strip_label.py."""
    near = []
    for key, boxes, svg, _ in at_fit(page, site, changes):
        lines = evaluate_settled(svg, SEGMENTS)
        label_tags = evaluate_settled(svg, LABEL_TAGS)
        px_per_mm = evaluate_settled(svg, LABELS)[0]["pxPerMm"]
        checked = 0
        for label, tags in zip(boxes, label_tags):
            if not any(STRIP_VIEWS.match(t) for t in tags):
                continue
            if not set(label["text"]) & set("gjpqy,;()[]{}|_@"):
                # No descenders: the ink is from the baseline up, the box without the 0.25 x
                # size below the baseline that the core's text box allows for descenders.
                label = dict(label, box=[*label["base"], *label["box"][2:]])
            view = next(t for t in tags if STRIP_VIEWS.match(t))
            for line_tags, points in lines:
                if view not in line_tags:
                    continue
                for a, b in zip(points, points[1:]):
                    gap = clearance(label["box"], (a, b)) * px_per_mm
                    if gap < CLEAR_PX:
                        near.append((key, label["text"], tags[-1], line_tags[-1], round(gap, 2)))
            checked += 1
        assert checked >= STRIP_LABELS[key], key
    # Every label near a line, not the first: (tab, label, its group, the line's group, gap in px).
    assert sorted(set(near)) == []


# The designs of the tire gate: those above, and a tall front end, whose Side tab is scaled to
# 0.30 px/mm (its labels are the larger in mm), which is not one of the shared cases.
TIRE_AT_FIT = {**AT_FIT, "tall front end": dict(fork_length=600.0, head_tube_length=300.0)}


@pytest.mark.parametrize("changes", TIRE_AT_FIT.values(), ids=TIRE_AT_FIT.keys())
def test_every_label_clear_of_the_tire_lines(page, site, changes):
    """FR-18a, FR-28: at the whole-drawing view of the default 1280 x 720 window, with the labels
    enlarged to 9 px, no label of the Side tab, and no label of the Chainstays tab, has its ink
    box nearer than 2 screen px to a rendered line of the tire: the side view's arcs and the
    section circles of the along views. The tire widths 20, 60 (the default) and 130 are among
    the cases (tests/fit.py), and so is every other design the label tests run."""
    near, counts = [], {}
    for key, boxes, svg, _ in at_fit(page, site, changes, tabs=("side", "chainstays")):
        lines = evaluate_settled(svg, SEGMENTS)
        px_per_mm = evaluate_settled(svg, LABELS)[0]["pxPerMm"]
        tire = [(tags, points) for tags, points in lines if any(t.startswith("RefTire")
                                                                for t in tags)]
        counts[key] = {t for tags, _ in tire for t in tags if t.startswith("RefTire")}
        for label in boxes:
            if not set(label["text"]) & set("gjpqy,;()[]{}|_@"):
                label = dict(label, box=[*label["base"], *label["box"][2:]])
            for tags, points in tire:
                for a, b in zip(points, points[1:]):
                    gap = clearance(label["box"], (a, b)) * px_per_mm
                    if gap < CLEAR_PX:
                        near.append((key, label["text"], tags[-1], round(gap, 2)))
    # the lines were there to be tested: the arcs and the section on Side, the section on
    # Chainstays
    assert counts == {"side": {"RefTire", "RefTireSection"}, "chainstays": {"RefTireSection"}}
    assert sorted(set(near)) == []


def _dimension_lines(core: ET.Element) -> dict:
    """{Dim tag: (A, B, u, feature side)} for every linear dimension in the core's SVG."""
    out = {}
    for g in core.iter("{http://www.w3.org/2000/svg}g"):
        tag = g.get("data-tag") or ""
        if tag.startswith("Dim"):
            paths = [[(float(e.get("x1")), float(e.get("y1"))),
                      (float(e.get("x2")), float(e.get("y2")))]
                     for e in g.iter("{http://www.w3.org/2000/svg}line")]
            dim = dimension_of(paths)
            if dim:
                out[tag] = dim
    return out


# The linear dimensions of each tab whose labels are checked: the Side tab's ten and the seat stay
# view's three (length, and the spacing at each end); the Chainstays tab's chainstay view's four
# (with O.L.D.) and the chainstays' length; the Seat stays tab's length and length to tip (FR-5a).
# The default design bends its stays at two points: the along view dimensions both stations
# (FR-19a), two more, and the bend-plane view each bend's position and offset (FR-18), four more
# (counted from the core's drawing of the default, by tag).
LINEAR_DIMENSIONS = {"side": 13 + 2, "chainstays": 5 + 2 + 4, "seatstays": 2 + 4}


@pytest.mark.parametrize("view", TABS)
def test_labels_grow_away_from_their_line(page, site, view):
    """FR-18 placement, FR-28: each linear dimension's label sits on the side its top faces,
    so at the whole-drawing view, enlarged to 9 px about its anchor on its baseline, it grows away from its own
    dimension line: from baseline to top it stays wholly on its side, never crossed by the
    line. (The linear labels have no descenders, so nothing of them lies below the baseline; the
    bend labels, "R300.0mm, turn 4.8", are not linear dimensions and are not checked here.)"""
    [(_, boxes, _, core)] = at_fit(page, site, tabs=(view,))
    lines = _dimension_lines(core)
    checked = 0
    for label in boxes:
        if label["tag"] not in lines:
            continue  # an angle label or a bend label
        assert not set(label["text"]) & set("gjpqy,;()[]{}|_@"), label["text"]
        A, B, u, _ = lines[label["tag"]]
        n = (-u[1], u[0])
        points = label["base"] + label["box"][2:]
        dist = [(x - A[0]) * n[0] + (y - A[1]) * n[1] for x, y in points]
        # Either wholly on one side of the line, or (a label set in line with its dimension line,
        # FR-19a: an along view's length and stations) wholly beyond one end of it, along the
        # line, so that it grows along the line away from that end and is never crossed by it.
        along = [(x - A[0]) * u[0] + (y - A[1]) * u[1] for x, y in points]
        span = math.dist(A, B)
        assert (all(d > 0 for d in dist) or all(d < 0 for d in dist)
                or all(a <= 0 for a in along) or all(a >= span for a in along)), (
            label["text"], dist, along)
        checked += 1
    assert checked == LINEAR_DIMENSIONS[view]


def test_labels_readable_when_turned(page, site):
    """FR-28: the 9 px minimum is measured on screen, whatever transform puts the drawing
    there: with the Side view turned 30° by CSS, every label is still shown 9 px tall at the whole-drawing view."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    assert_readable_at_whole_view(side)
    page.locator("#view-side").evaluate("(e) => { e.style.transform = 'rotate(30deg)'; }")
    page.get_by_role("button", name="Reset view").click()
    for label in settled_labels(side):
        assert label["shownPx"] == pytest.approx(MIN_PX, abs=size_tolerance(label)), label


LABEL_MIN = "(e) => e.style.getPropertyValue('--label-min')"


def test_no_screen_position_keeps_label_size(page, site):
    """FR-28: a drawing with no position on screen (`getScreenCTM()` null, which the DOM
    allows for an element that is not rendered) has no scale. A Reset view or a resize then leaves
    the labels' minimum as it was, with no error; with its position back, its labels show
    9 px tall at the whole-drawing view. Chromium and Firefox return a matrix even for a hidden or detached
    drawing, so the null is put on this one element."""
    open_ready(page, site)
    host, side = page.locator("#view-side"), page.locator("#view-side svg")
    assert_readable_at_whole_view(side)
    before = host.evaluate(LABEL_MIN)
    assert float(before) > 0
    side.evaluate("(s) => { s.getScreenCTM = () => null; }")
    page.get_by_role("button", name="Reset view").click()
    page.set_viewport_size({"width": 1000, "height": 640})
    page.wait_for_timeout(200)  # the ResizeObserver runs a moment after the resize
    assert host.evaluate(LABEL_MIN) == before
    side.evaluate("(s) => { delete s.getScreenCTM; }")
    page.get_by_role("button", name="Reset view").click()
    assert_readable_at_whole_view(side)


ODD_SIZES = ("3.50", " 3.5", "0", "1e999")  # labels the core never writes
LABEL_RULES = """() => [...document.getElementById('label-sizes').sheet.cssRules].map(
  (r) => r.selectorText)"""


def test_label_size_rules_only_for_plain_numbers(page, site):
    """FR-28: a label's size reaches the page's CSS only as a plain, finite, positive number,
    by the attribute's exact text (a CSS attribute selector compares text). A drawing with
    extra labels sized "3.50", " 3.5", "0" and "1e999" gets one more rule, for "3.50", whose
    label then shows at least 9 px at the whole-drawing view; the others get none, and no page error occurs."""
    extra = "".join(f'<text x="0" y="0" transform="scale(1,-1)" font-size="{size}" '
                    f'text-anchor="middle">odd{i}</text>' for i, size in enumerate(ODD_SIZES))
    serve_bridge(page, (
        '    if not req.get("odd_sizes"):\n'
        '        reply = _update(dict(req, odd_sizes=True), out)\n'
        '        if reply.get("side_svg"):\n'
        f'            reply["side_svg"] = reply["side_svg"].replace("</g></svg>", {extra!r}\n'
        '                                                          + "</g></svg>")\n'
        '        return reply\n'))
    open_ready(page, site)
    side = page.locator("#view-side svg")
    expect(side.locator("text", has_text="odd3")).to_have_count(1)
    assert sorted(page.evaluate(LABEL_RULES)) == [
        '.svg-view [font-size="3.5"]', '.svg-view [font-size="3.50"]']
    deadline = time.monotonic() + 5
    while True:
        [odd] = [l for l in side.evaluate(LABELS) if l["text"] == "odd0"]
        if odd["shownPx"] >= MIN_PX - size_tolerance(odd) or time.monotonic() > deadline:
            break
        page.wait_for_timeout(50)
    assert odd["truePx"] < MIN_PX, odd
    assert odd["shownPx"] == pytest.approx(MIN_PX, abs=size_tolerance(odd)), odd


def test_pdf_unchanged(page, site):
    """FR-28, FR-30: with the labels shown enlarged on screen, the PDF download is still the
    core's `make_pdf` for the same values and date, byte for byte."""
    open_ready(page, site)
    labels = settled_labels(page.locator("#view-side svg"))
    assert all(l["shownPx"] > l["truePx"] * 1.5 for l in labels), "labels enlarged at the whole-drawing view"
    pdf = Path(download(page, "PDF").path())
    dates = set(re.findall(r"Date: (\d{4}-\d{2}-\d{2})", pdf_tools.text(pdf)))
    assert len(dates) == 1, dates
    values = defaults()
    frame, problems = check(values)
    assert problems == []
    assert pdf.read_bytes() == make_pdf(frame, values, dates.pop())
