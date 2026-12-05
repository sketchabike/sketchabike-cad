# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Drawing labels on screen (PRD FR-28, with FR-30 for the PDF).

On screen every label of the Side and Rear drawings is shown at least 9 px tall, and at its
true size (3.5 mm, FR-21) once that is larger; each label grows about its own anchor point.
The SVG's own text attributes and the PDF stay as the core writes them.

A label's size on screen is its effective font size (the browser's computed `font-size`, in
the drawing's mm) times its scale on screen (`getScreenCTM()`). Its true size on screen is its
`font-size` attribute times the drawing's pixels per mm. The rectangle the browser reports
for SVG text is not used: Firefox makes it much taller than the font.
"""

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
from playwright.sync_api import expect
from test_form import VIEWBOX, core_rear_svg, core_side_svg
from test_rear_page import STAY_TOPS
from test_side_page import dimension_of
from test_strip_label import clearance

from sabcad.drawing.sheet import make_pdf
from sabcad.params import PARAMS, defaults
from sabcad.validate import check

REAR_DROPOUTS = next(p for p in PARAMS if p.name == "rear_dropout").choices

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
    then. The zoom is about the label starting with `about`, or the drawing's centre."""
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


def show_rear(page):
    page.get_by_role("tab", name="Rear").click()
    rear = page.locator("#view-rear svg")
    expect(rear).to_be_visible()
    return rear


def show_side(page):
    page.get_by_role("tab", name="Side").click()
    side = page.locator("#view-side svg")
    expect(side).to_be_visible()
    return side


def test_labels_readable_at_whole_view(page, site):
    """FR-28: at the whole-drawing view (Reset view) every label of the Side and Rear drawings is
    shown 9 px tall, though its true 3.5 mm is smaller on screen. This holds for the first
    drawing, on opening the Rear tab, after the pane is resized, after a zoom and Reset view, and
    for a new drawing of another size, in the tab shown and in the one hidden meanwhile."""
    open_ready(page, site)
    side = page.locator("#view-side svg")
    assert_readable_at_whole_view(side)
    screenshot(page, "labels-whole-view-side")
    rear = show_rear(page)
    wide = assert_readable_at_whole_view(rear)
    screenshot(page, "labels-whole-view-rear")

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

    before = side.evaluate(VIEWBOX)
    page.keyboard.down("Control")
    page.mouse.wheel(0, 50)
    page.keyboard.up("Control")
    expect(side).not_to_have_attribute("viewBox", before)
    labels = settled_labels(side)
    for label in labels:
        assert label["truePx"] < MIN_PX, "the pinch zoomed out below the true size"
        assert label["shownPx"] == pytest.approx(MIN_PX, abs=size_tolerance(label)), label


@pytest.mark.parametrize("view", ["side", "rear"])
def test_label_anchor_fixed(page, site, view):
    """FR-28: each label is scaled about its own anchor point. Its anchor (by its
    text-anchor: start, middle or end, on its baseline, turned with the text: FR-18) is at
    the same place on the drawing, within 1 screen pixel, when shown enlarged at the whole-drawing view and when
    shown at its true size."""
    open_ready(page, site)
    svg = show_rear(page) if view == "rear" else page.locator("#view-side svg")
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


@pytest.mark.parametrize("view", ["side", "rear"])
def test_svg_text_attributes_unchanged(page, site, view):
    """FR-28: while the labels are shown enlarged on screen, and after a zoom, every label in
    the page's SVG has the attributes (`font-size` in mm, `x`, `y` and the rest) and text that
    `view_svg` wrote: only the display changes."""
    open_ready(page, site)
    if view == "rear":
        svg, expected = show_rear(page), core_texts(core_rear_svg(defaults()))
    else:
        svg, expected = page.locator("#view-side svg"), core_texts(core_side_svg(defaults()))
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


def whole_view_boxes(page, site, view: str, changes: dict | None = None) -> tuple:
    """The labels' boxes at the whole-drawing view in the default window, once shown at 9 px, and the drawing's
    SVG as the core wrote it: for the defaults with `changes` entered in the form."""
    values = {**defaults(), **(changes or {})}
    open_ready(page, site)
    assert page.viewport_size == DEFAULT_WINDOW
    enter(page, values)
    svg = show_rear(page) if view == "rear" else show_side(page)
    assert_readable_at_whole_view(svg)
    core = core_rear_svg(values) if view == "rear" else core_side_svg(values)
    return svg.evaluate(BOXES), svg, ET.fromstring(core)


BENT = dict(chainstay_bend1_offset=20.0, seat_stay_bend1_offset=12.0, seat_stay_bend1_plane=90.0,
            fork_blade_bend1_pos=150.0, fork_blade_bend1_offset=15.0)

WRAPS = {"wrap": dict(ss_top_style="wraparound"),
         "wrap above top tube": dict(ss_top_style="wraparound", seat_tube_extension=80.0,
                                     seat_stay_offset=-30.0)}

# Each drawing at the whole-drawing view; the Rear one with each of page 3's seat stay tops (FR-5a), on both
# layouts (tests/test_rear_page.py, STAY_TOPS), and with each rear dropout style (FR-11).
AT_FIT = {"side": ("side", {})} | {
    f"rear {layout} {name}": ("rear", dict(changes, layout=layout))
    for layout in ("diamond", "hellenic") for name, changes in STAY_TOPS.items()} | {
    f"rear {style}": ("rear", {"rear_dropout": style}) for style in REAR_DROPOUTS} | {
    # Bent tubes (curves): a plan-plane chainstay bend, a side-plane seat stay bend and a fork
    # blade bend, within the F3 limit; the true-length views gain a strip and bend-plane views.
    f"{view} bent": (view, BENT) for view in ("side", "rear")} | {
    # A wrap-around seat stay (FR-5a): below the top tube at the default offset, and above it
    # (the seat tube extended, the stays' top node above its joint with the top tube).
    f"{view} {name}": (view, changes) for view in ("side", "rear")
    for name, changes in WRAPS.items()}


@pytest.mark.parametrize("view, changes", AT_FIT.values(), ids=AT_FIT.keys())
def test_labels_inside_view_at_fit(page, site, view, changes):
    """FR-28: at the whole-drawing view in a 1280 x 720 window, every label's box at its shown size (9 px), turned
    with its text, lies inside the drawing's viewBox: no label is clipped. On Rear, for each
    of page 3's seat stay tops (FR-5a), on both layouts."""
    boxes, svg, _ = whole_view_boxes(page, site, view, changes)
    x0, y0, w, h = (float(v) for v in svg.evaluate(VIEWBOX).split())
    for label in boxes:
        for x, y in label["box"]:
            assert x0 <= x <= x0 + w and -(y0 + h) <= y <= -y0, label


@pytest.mark.parametrize("view, changes", AT_FIT.values(), ids=AT_FIT.keys())
def test_labels_clear_at_fit(page, site, view, changes):
    """FR-28, FR-18: at the whole-drawing view in a 1280 x 720 window, with the 9 px minimum in force, no two
    labels' boxes overlap: on Rear that includes the three stacked dropout dimensions, and
    the seat stay's stacked length and length to tip and its cap angle, for each of page 3's
    seat stay tops (FR-5a), on both layouts."""
    boxes, _, _ = whole_view_boxes(page, site, view, changes)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not pdf_tools.overlap(a["box"], b["box"]), (a["text"], b["text"])


# Every straight line of the drawing, in the same coordinates as BOXES: [group tag, [[x, y], ...]]
# for each <line> and <polyline>, the group tag that of the nearest marked group.
SEGMENTS = """(svg) => {
  const toDrawing = svg.getScreenCTM().inverse();
  const at = (e, x, y) => {
    const q = new DOMPoint(x, y).matrixTransform(e.getScreenCTM()).matrixTransform(toDrawing);
    return [q.x, -q.y];
  };
  const tag = (e) => e.closest('[data-tag]')?.getAttribute('data-tag');
  return [...svg.querySelectorAll('line')].map((e) => [tag(e), [
      at(e, e.x1.baseVal.value, e.y1.baseVal.value), at(e, e.x2.baseVal.value, e.y2.baseVal.value)]])
    .concat([...svg.querySelectorAll('polyline')].map((e) => [tag(e),
      [...e.points].map((p) => at(e, p.x, p.y))]));
}"""

STRIPS = {"wrap": dict(ss_top_style="wraparound"),
          "wrap, seat stay bent below": dict(ss_top_style="wraparound",
                                             seat_stay_bend1_offset=12.0),
          "bent stays": BENT,
          "bent stays, butted": dict(BENT, ss_top_style="butted")}
CLEAR_PX = 2.0  # on screen, the least gap between a label and the strip's own lines
TOUCH_PX = 0.5  # and between it and another dimension's line: the stack's own limit


@pytest.mark.parametrize("changes", STRIPS.values(), ids=STRIPS.keys())
def test_strip_length_label_clear_of_lines(page, site, changes):
    """FR-18, FR-28: at the whole-drawing view, with the labels enlarged to 9 px about their
    baselines, the developed strip's length label stays at least 2 screen px clear of the
    strip's own lines (its bend ticks, outline, centre line and axle mark) and of the
    Rear drawing's other non-dimension lines, and does not touch another dimension's line
    (at least 0.5 px): the stacked length to tip, STACK_STEP away, is as near as a label
    that grows with the whole drawing's scale can be kept by a step that does not. The
    check is the core's (tests/test_strip_label.py, which holds the PDF's size to the full
    label gap), on the boxes and lines as the page shows them."""
    boxes, svg, _ = whole_view_boxes(page, site, "rear", changes)
    lines = svg.evaluate(SEGMENTS)
    px_per_mm = svg.evaluate(LABELS)[0]["pxPerMm"]
    strips = [b for b in boxes if (b["tag"] or "").startswith("Dim") and b["tag"].endswith("Developed")]
    assert strips and any(t.startswith("Dim") and t.endswith("Ticks")
                          for t, _ in lines), "the design has a strip with bend ticks"
    for label in strips:
        for tag, points in lines:
            if tag == label["tag"]:
                continue
            least = TOUCH_PX if tag.startswith("Dim") and not tag.endswith("Ticks") else CLEAR_PX
            for a, b in zip(points, points[1:]):
                gap = clearance(label["box"], (a, b)) * px_per_mm
                assert gap >= least, (label["text"], tag, gap, a, b)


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


@pytest.mark.parametrize("view", ["side", "rear"])
def test_labels_grow_away_from_their_line(page, site, view):
    """FR-18 placement, FR-28: each linear dimension's label sits on the side its top faces,
    so at the whole-drawing view, enlarged to 9 px about its anchor on its baseline, it grows away from its own
    dimension line: from baseline to top it stays wholly on its side, never crossed by the
    line. (The labels have no descenders, so nothing of them lies below the baseline.)"""
    boxes, _, core = whole_view_boxes(page, site, view)
    lines = _dimension_lines(core)
    checked = 0
    for label in boxes:
        assert not set(label["text"]) & set("gjpqy,;()[]{}|_@"), label["text"]
        if label["tag"] not in lines:
            continue  # an angle label
        A, _, u, _ = lines[label["tag"]]
        n = (-u[1], u[0])
        dist = [(x - A[0]) * n[0] + (y - A[1]) * n[1]
                for x, y in label["base"] + label["box"][2:]]
        assert all(d > 0 for d in dist) or all(d < 0 for d in dist), (label["text"], dist)
        checked += 1
    assert checked == {"side": 10, "rear": 8}[view]  # rear: with the length to tip (FR-5a)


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
