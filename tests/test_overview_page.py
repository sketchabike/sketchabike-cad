# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDF page 1, the overview: FR-17, FR-18, FR-20, FR-21.

Page 1 is the side elevation (FR-18) fitted to one landscape A4 page at 1:N. Its text is
3 mm and its lines keep the FR-21 weights on the paper; it says "Overview - not to scale
(1:N)"; its title block has a 100 mm scale bar drawn at 1:N in place of the 1:1 ruler and
print note. Everything is read back from the PDF (content stream and Poppler, as for the
1:1 pages in test_side_page and test_rear_page), and N from the page's own heading.
"""

import functools
import math
import re
from pathlib import Path

import pdf_tools
import pytest
from test_pdf import THREE_WARNINGS
from test_side_page import CASES as SIDE_CASES
from test_side_page import (
    SIDE_LABELS_HW1,
    _bb_on_page,
    _tube_quads,
    check_breaks,
    check_dimension_text,
    dim_labels,
    label_quads,
)

from sabcad import __version__
from sabcad.drawing.primitives import (
    Arc,
    Circle,
    Line,
    Marked,
    Polyline,
    Text,
    View,
    scale,
    text_width,
)
from sabcad.drawing.bends import bend_table_view
from sabcad.drawing.compose import page2_view, page3_views
from sabcad.drawing.rear import second_row
from sabcad.drawing.sheet import STAY_NOTE, make_pdf, title_numbers
from sabcad.drawing.side import side_view
from sabcad.outputs import check_pdf
from straight import straight_defaults

from sabcad.params import defaults
from sabcad.pdf.page import (
    MARGIN,
    MIN_TITLE_HEIGHT,
    TITLE_ROW,
    PageTooLarge,
    TitleBlock,
    layout_page,
    overview_page,
    overview_view,
    title_min_width,
)
from sabcad.pdf.writer import render_pdf
from sabcad.solve import solve
from sabcad.validate import check

PT = 72 / 25.4
TODAY = "2026-12-01"
OUT = Path(__file__).resolve().parent.parent / "tmp" / "test-output"

A4 = (297.0, 210.0)  # FR-17: landscape A4, mm
TEXT = 3.0  # FR-17: text height on page 1, mm
WIDTH_PT = {"outline": 0.35 * PT, "center": 0.25 * PT, "dim": 0.18 * PT,
            "ref": 0.18 * PT}  # FR-21
HEADING = re.compile(r"Overview - not to scale \(1:(\d+)\)")  # FR-17
DRAWING = ("Center", "SteeringAxis", "Outline", "Axle", "Dim")  # side view groups (FR-18)

# The side page's cases (both layouts, the published frames, range ends), the defaults, and
# a design with all three warnings, whose title block band is four rows taller (FR-21).
CASES = dict(SIDE_CASES)
CASES["default diamond"] = dict(straight_defaults(), layout="diamond")
CASES["default hellenic"] = dict(straight_defaults(), layout="hellenic")
CASES["three warnings"] = dict(THREE_WARNINGS, design_name="Three warnings")
# the tire's arcs are lines the labels must clear: the narrowest and widest tire, and the default
# curved design (FR-18a)
for _width in (20.0, 130.0):
    CASES[f"default diamond tire {_width:g}"] = dict(straight_defaults(), rear_tire_width=_width)
CASES["curved defaults"] = defaults()


@functools.cache
def _render(name):
    """Check and solve, write the sheet to tmp/test-output/overview-<name>.pdf; return
    (frame, path, the pages' content streams). The frame carries its design warnings, as
    the sheet a user makes does."""
    values = CASES[name]
    frame, problems = check(dict(values))
    assert problems == []
    data = make_pdf(frame, values, TODAY)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / ("overview-" + re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".pdf")
    path.write_bytes(data)
    return frame, path, pdf_tools.content_streams(data)


def _n(stream) -> int:
    """N of the page's heading, "Overview - not to scale (1:N)"; it must be there once."""
    [n] = [int(m[1]) for _, text, _, _, _ in pdf_tools.text_runs(stream)
           if (m := HEADING.fullmatch(text))]
    return n


def _side_at(name):
    """The side view of a case laid out for a given text size (model mm)."""
    frame, values = solve(CASES[name]), CASES[name]
    return lambda size: side_view(frame, bb_shell_od=values["bb_shell_od"], text_size=size)


def _in_drawing(tags) -> bool:
    return any(t.startswith(DRAWING) for t in tags)


def _band(stream) -> float:
    """Height of the page's title block band, mm, from its frame (FR-21): the frame stands on
    the bottom margin and the band's top 5 mm above it are kept empty. The band is 50 mm,
    or taller by whole 6 mm rows."""
    _, y0, _, y1 = pdf_tools.title_frame(stream)
    assert y0 == pytest.approx(MARGIN, abs=1e-3)
    band = y1 + 5 - MARGIN
    rows = (band - MIN_TITLE_HEIGHT) / TITLE_ROW
    assert rows == pytest.approx(round(rows), abs=1e-3) and round(rows) >= 0, band
    return band


# --- FR-17 pages --------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_four_pages_overview_on_a4(name):
    """FR-17: the sheet is one PDF of four pages, and page 1, the overview, is landscape
    A4, 297 x 210 mm (0.01 mm), as pdfinfo reads it."""
    _, path, _ = _render(name)
    check_pdf(path, 4)
    sizes = pdf_tools.page_sizes_pt(path)
    assert len(sizes) == 4
    assert (sizes[0][0] / PT, sizes[0][1] / PT) == pytest.approx(A4, abs=0.01)


@pytest.mark.parametrize("name", list(CASES))
def test_one_to_one_pages_unchanged(name):
    """FR-17, FR-22: pages 2 and 3 are the 1:1 side elevation with the along views and the
    rear triangle's details exactly as the 1:1 layout makes them on its own (layout_page of
    page2_view and page3_views at the FR-21 text size): the same content streams, byte for
    byte, and the same page sizes. The overview is added in front and changes nothing on
    them. Both carry the stay note."""
    frame, path, streams = _render(name)
    v = CASES[name]
    title = TitleBlock(v["design_name"], TODAY, frame.layout, __version__,
                       title_numbers(frame.numbers), tuple(w.message for w in frame.warnings),
                       (STAY_NOTE,))  # the note row of pages 2 and 3 (FR-20)
    table = bend_table_view(frame)  # the bend table stands on page 3 of a bent design
    alone = render_pdf([
        layout_page([page2_view(frame, v)], title),
        layout_page([*page3_views(frame, v), *([table] if table else [])], title,
                    second_row(frame))])
    assert streams[1:3] == pdf_tools.content_streams(alone)
    boxes = re.findall(rb"/MediaBox \[[^\]]*\]", path.read_bytes())
    assert boxes[1:3] == re.findall(rb"/MediaBox \[[^\]]*\]", alone)


@pytest.mark.parametrize("name", list(CASES))
def test_overview_has_no_stay_note(name):
    """FR-17, FR-20: the stay note is on pages 2 and 3 only: page 1's text has none of it,
    whatever the design, and its band is as the numbers and warnings make it."""
    _, path, streams = _render(name)
    assert "Stays are drawn" not in pdf_tools.text(path, 1)
    assert STAY_NOTE.split()[0] not in [t for _, t, *_ in pdf_tools.text_runs(streams[0])]
    for page in (2, 3):
        assert "Stays are drawn" in pdf_tools.text(path, page)


# --- FR-17 scale ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_overview_scale_is_smallest_that_fits(name):
    """FR-17, FR-21: N, read from the heading, is the smallest whole number at which the
    side view, laid out for 3 mm text on the paper and drawn at 1:N, fits A4 inside the
    15 mm margins and above the title block's band, 50 mm or taller by its extra rows (the
    drawing area shrinks to match): every drawn path and drawing label on page 1 lies in
    that area (0.001 mm), and at 1:(N-1) the drawing does not fit it."""
    _, _, streams = _render(name)
    n = _n(streams[0])
    x0, y0 = MARGIN, MARGIN + _band(streams[0])
    x1, y1 = A4[0] - MARGIN, A4[1] - MARGIN
    points = [p for tags, _, _, pts in pdf_tools.stroked_paths(streams[0])
              if _in_drawing(tags) for p in pts]
    points += [p for tags, text, size, origin, angle in pdf_tools.text_runs(streams[0])
               if _in_drawing(tags)
               for p in pdf_tools.run_quad(origin, angle, text_width(text, size), size)]
    assert len(points) > 100  # not vacuous: the whole side view is there
    for x, y in points:
        assert x0 - 1e-3 <= x <= x1 + 1e-3 and y0 - 1e-3 <= y <= y1 + 1e-3, (x, y)
    if n > 1:
        bx0, by0, bx1, by1 = overview_view(_side_at(name), n - 1).bbox()
        assert bx1 - bx0 > x1 - x0 or by1 - by0 > y1 - y0


@pytest.mark.parametrize("name", list(CASES))
def test_overview_drawn_at_its_scale(name):
    """FR-17: page 1 is drawn at the 1:N its heading states: each main tube's center line
    is its model length divided by N (0.01 mm)."""
    frame, _, streams = _render(name)
    n = _n(streams[0])
    paths = pdf_tools.stroked_paths(streams[0])
    for tag, key in (("CenterTopTube", "top_tube"), ("CenterDownTube", "down_tube"),
                     ("CenterSeatTube", "seat_tube"), ("CenterHeadTube", "head_tube")):
        [pts] = [pts for tags, _, _, pts in paths if tag in tags]
        drawn = math.dist(pts[0], pts[-1])
        assert drawn == pytest.approx(frame.numbers["tube_length:" + key] / n, abs=0.01), tag


def test_default_scales():
    """FR-17, FR-21: the default frames, diamond and Hellenic, are drawn at 1:8 on page 1.
    Their title block lists twenty numbers, three columns of seven rows, so its band is one
    row over the minimum, 56 mm, leaving 124 mm above it. Laid out for 3 mm text with gaps
    and ticks to match, the drawings are 157 x 115 mm at 1:8 and 127 mm tall at 1:7."""
    for name in ("default diamond", "default hellenic"):
        _, _, streams = _render(name)
        assert _band(streams[0]) == pytest.approx(56.0, abs=1e-3), name
        assert _n(streams[0]) == 8, name


# --- FR-17 labels, text and lines -----------------------------------------------------------


@pytest.mark.parametrize("name", list(CASES))
def test_overview_labels_same_as_side_page(name):
    """FR-17: every dimension and angle label of the side elevation (page 2) is on page 1,
    in the same dimension group, with the same text."""
    _, _, streams = _render(name)
    labels = dim_labels(streams[0])
    assert len(labels) == 12
    assert labels == dim_labels(streams[1])


def test_overview_labels_hw1():
    """FR-17, FR-18: HW-1's page 1 labels are FR-18's exact strings with HW-1's values."""
    assert dim_labels(_render("HW-1")[2][0]) == SIDE_LABELS_HW1


@pytest.mark.parametrize("name", list(CASES))
def test_overview_dimension_text_along_line(name):
    """FR-18 on page 1 ("every page"), FR-17: each linear dimension's 3 mm label runs along
    its line, upright, centered on it, on the side FR-18 says, its box the label gap clear of
    the line, with the gap and the ticks grown with the text (LABEL_GAP and TICK x 3/3.5 on
    the paper); angle labels are horizontal. All ten linear dimensions are checked."""
    _, _, streams = _render(name)
    assert check_dimension_text(streams[0]) == 10


def _style(tags) -> str:
    """The FR-21 style a page 1 path must have: dimensions and axle marks are drawn as
    dimensions, center lines and the steering axis as center lines, the rest (tube
    outlines, the title block frame and the scale bar) as outlines."""
    if any(t.startswith("RefTire") for t in tags):
        return "ref"
    if any(t.startswith(("Dim", "Axle")) for t in tags):
        return "dim"
    if any(t.startswith(("Center", "SteeringAxis")) for t in tags):
        return "center"
    return "outline"


@pytest.mark.parametrize("name", ["HW-1", "HW-2", "default diamond", "default hellenic"])
def test_overview_text_3mm_and_line_weights(name):
    """FR-17, FR-21: on page 1 every text (drawing labels, heading, title block) is 3 mm on
    the paper, and every stroked path has its FR-21 width on the paper: dimensions 0.18 mm,
    center lines 0.25 mm, outlines 0.35 mm, the tire's reference lines 0.18 mm."""
    _, _, streams = _render(name)
    runs = pdf_tools.text_runs(streams[0])
    assert len(runs) > 40  # labels, heading, title block
    for _, text, size, _, _ in runs:
        assert size == pytest.approx(TEXT, abs=1e-4), text
    paths = pdf_tools.stroked_paths(streams[0])
    assert {_style(tags) for tags, _, _, _ in paths} == {"dim", "center", "outline", "ref"}
    for tags, width, _, _ in paths:
        assert width == pytest.approx(WIDTH_PT[_style(tags)], abs=1e-3), tags


@pytest.mark.parametrize("name", list(CASES))
def test_overview_text_clear(name):
    """FR-17, FR-18 legibility on page 1, at any N: no text (labels, heading, title block)
    overlaps another, a tube body, or any drawn line (dimension lines are broken behind
    other labels; outlines and center lines never are), as on the 1:1 page
    (test_side_page.test_text_clear); boxes from the content stream, shrunk 0.2 mm. Every
    text's box lies inside the page's 15 mm margins."""
    frame, _, streams = _render(name)
    quads = label_quads(streams[0])
    for i, (ta, a) in enumerate(quads):
        for tb, b in quads[i + 1:]:
            assert not pdf_tools.overlap(a, b), (ta, tb)
    tubes = _tube_quads(frame, CASES[name], _bb_on_page(streams[0]), 1 / _n(streams[0]))
    paths = pdf_tools.stroked_paths(streams[0])
    for text, quad in quads:
        for tube in tubes:
            assert not pdf_tools.overlap(quad, tube), (text, "tube")
        for tags, _, closed, pts in paths:
            for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                assert not pdf_tools.overlap(quad, list(seg)), (text, tags)
    for text, quad in label_quads(streams[0], shrink=0):
        for x, y in quad:
            assert MARGIN - 1e-3 <= x <= A4[0] - MARGIN + 1e-3, text
            assert MARGIN - 1e-3 <= y <= A4[1] - MARGIN + 1e-3, text


@pytest.mark.parametrize("name", list(CASES))
def test_overview_draws_the_tire_arcs_about_the_rear_axle(name):
    """FR-17, FR-18a: page 1 draws the side view's tire arcs, in the ref style, about the rear
    axle at 1:N: every point of every piece is R / N or (R - w) / N from the axle's place on the
    page (the BB's place plus the axle's offset from the BB, by hand, over N)."""
    frame, _, streams = _render(name)
    values, n = CASES[name], _n(streams[0])
    bb = _bb_on_page(streams[0])
    axle = (bb[0] + (frame.nodes["rear_axle"][0] - frame.nodes["bb"][0]) / n,
            bb[1] + (frame.nodes["rear_axle"][2] - frame.nodes["bb"][2]) / n)
    arcs = [p for p in pdf_tools.stroked_paths(streams[0]) if p[0] and p[0][-1] == "RefTire"]
    assert arcs
    radii = [values["rear_wheel_radius"] / n]
    if values["rear_wheel_radius"] > values["rear_tire_width"]:
        radii.append((values["rear_wheel_radius"] - values["rear_tire_width"]) / n)
    for tags, width, closed, pts in arcs:
        assert width == pytest.approx(0.18 * PT, abs=1e-4) and not closed
        for point in pts:
            assert min(abs(math.dist(point, axle) - r) for r in radii) < 0.01, (name, point)


@pytest.mark.parametrize("name", list(CASES))
def test_overview_lines_break_behind_labels(name):
    """FR-18 on page 1: no dimension or extension line passes behind another dimension's
    label (such as the WB extension line under the rake label): each is broken there,
    leaving at least 1 mm clear around the label's box on the paper."""
    _, _, streams = _render(name)
    assert check_breaks(streams[0]) > 30


# --- FR-17 heading, title block and scale bar -----------------------------------------------


@pytest.mark.parametrize("name", ["HW-1", "HW-2"])
def test_overview_heading_and_title_block(name):
    """FR-17, FR-20: page 1 says "Overview - not to scale (1:N)" (Poppler reads it) and
    carries the title block: design name, date, layout, version and the derived numbers."""
    frame, path, streams = _render(name)
    n = _n(streams[0])
    text = pdf_tools.text(path, page=1)
    assert f"Overview - not to scale (1:{n})" in text
    for s in (name, f"Date: {TODAY}", f"Layout: {frame.layout}", f"Sketch-A-Bike CAD {__version__}",
              "Wheelbase", f"{frame.numbers['wheelbase']:.1f}", "Trail",
              f"{frame.numbers['trail']:.1f}", "Chainstay tube, true 3D"):
        assert s in text, s


@pytest.mark.parametrize("name", list(CASES))
def test_every_number_in_the_title_block(name):
    """FR-20, FR-21, FR-5a: on each of the three pages the title block lists every derived
    number the numbers panel does, the seat stays' spacing at the top and their overlap
    among them: each label with its value to 0.1 next to it on its row. None is clipped:
    the block's texts lie inside its frame, which spans the page inside the 15 mm margins
    (page 1 stays A4), and no two of them overlap. Boxes from the content stream."""
    frame, path, streams = _render(name)
    numbers = title_numbers(frame.numbers)
    assert {"Seat stay spacing at top", "Seat stay overlap"} <= set(numbers)
    for stream, (w_pt, _) in zip(streams, pdf_tools.page_sizes_pt(path)):
        x0, y0, x1, y1 = pdf_tools.title_frame(stream)
        assert (x0, y0, x1) == pytest.approx((MARGIN, MARGIN, w_pt / PT - MARGIN), abs=0.01)
        block = [(text, origin, size) for tags, text, size, origin, _
                 in pdf_tools.text_runs(stream) if not tags and origin[1] < y1]
        for label, value in numbers.items():
            [(lx, ly)] = [origin for text, origin, _ in block if text == label]
            right = [(origin[0], text) for text, origin, _ in block
                     if abs(origin[1] - ly) < 1e-3 and origin[0] > lx]
            assert min(right)[1] == f"{value:.1f}", label
        quads = [pdf_tools.run_quad(origin, 0, text_width(text, size), size, 0.2)
                 for text, origin, size in block]
        for (text, _, _), quad in zip(block, quads):
            assert all(x0 < x < x1 and y0 < y < y1 for x, y in quad), text
        for i in range(len(quads)):
            for j in range(i + 1, len(quads)):
                assert not pdf_tools.overlap(quads[i], quads[j]), (block[i][0], block[j][0])


@pytest.mark.parametrize("name", list(CASES))
def test_overview_scale_bar(name):
    """FR-17, FR-20: page 1's title block has a 100 mm scale bar drawn at 1:N: a straight
    bar 100/N mm long on the paper (0.01 mm), inside the title block, labeled
    "100 mm at 1:N". The 1:1 ruler and the "Print at 100 %" note are not on page 1."""
    _, path, streams = _render(name)
    n = _n(streams[0])
    bar = [pts for tags, _, _, pts in pdf_tools.stroked_paths(streams[0]) if "ScaleBar" in tags]
    (ax, ay), (bx, by) = bar[0]
    assert ay == pytest.approx(by, abs=1e-6)
    assert bx - ax == pytest.approx(100 / n, abs=0.01)
    assert all(MARGIN <= y <= MARGIN + _band(streams[0]) - 5 for pts in bar for _, y in pts)
    labels = [t for tags, t, _, _, _ in pdf_tools.text_runs(streams[0]) if "ScaleBar" in tags]
    assert labels == [f"100 mm at 1:{n}"]
    assert "ScaleRuler" not in streams[0]
    assert "Print at 100 %" not in pdf_tools.text(path, page=1)


# --- the overview's layout rules ------------------------------------------------------------


def _title(name="Test"):
    return TitleBlock(name, TODAY, "diamond", __version__, {"Stack": 549.9, "Reach": 390.8})


def test_overview_that_never_fits_is_an_error():
    """FR-16, FR-17: a drawing that fits A4 at no 1:N up to the search limit is an error
    (PageTooLarge, so nothing is written), never an overflowing page: here a label that is
    wider than the page at any scale, since text keeps its 3 mm."""
    def view_at(size):
        return View("v", [Line((0, 0), (1000, 0), "outline"), Text((0, 10), "W" * 100, size)])

    with pytest.raises(PageTooLarge, match="overview"):
        overview_page(view_at, _title())


def _small_view(size):
    return View("v", [Line((0, 0), (1000, 0), "outline"), Text((0, 10), "WB", size)])


def test_overview_shortens_a_long_name():
    """FR-17: page 1 is always 297 x 210 mm. A design name too long for its title block
    is cut and ended with "…", by just enough: the shown name is the longest start of the
    name (trailing spaces dropped) that, with "…", lets the title block fit inside the
    margins. A name that fits is shown whole."""
    assert _name_on(overview_page(_small_view, _title("Short name"))) == "Short name"
    name = "Long " * 30
    page = overview_page(_small_view, _title(name))
    assert (page.width_mm, page.height_mm) == A4
    shown = _name_on(page)
    assert shown.endswith("…") and name.startswith(shown[:-1]) and shown[-2] != " "
    frame = next(i for i in page.items if isinstance(i, Polyline))
    assert max(x for x, _ in frame.points) == pytest.approx(A4[0] - MARGIN)
    longer = shown[:-1] + name[len(shown) - 1:].lstrip()[:1] + "…"  # one character more
    assert (title_min_width(_title(longer), _n_of(page), TEXT) > A4[0] - 2 * MARGIN
            >= title_min_width(_title(shown), _n_of(page), TEXT))


def _name_on(page) -> str:
    """The design name on a page: the title block's first text."""
    return next(i for i in page.items if isinstance(i, Text)).text


def _n_of(page) -> int:
    return next(int(m[1]) for i in page.items if isinstance(i, Text)
                and (m := HEADING.fullmatch(i.text)))


def test_long_name_shortened_on_page_1_only():
    """FR-17: in the sheet, a long design name is shortened with "…" on page 1, which stays
    297 x 210 mm, and shown in full on the 1:1 pages 2 and 3 (Poppler reads each page)."""
    name = "A very long design name for a frame " * 4
    values = dict(straight_defaults(), design_name=name)
    path = OUT / "overview-long-name.pdf"
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_bytes(make_pdf(solve(values), values, TODAY))
    w, h = pdf_tools.page_sizes_pt(path)[0]
    assert (w / PT, h / PT) == pytest.approx(A4, abs=0.01)
    page1 = pdf_tools.text(path, page=1)
    assert name.strip() not in page1 and "…" in page1
    for page in (2, 3):
        assert name.strip() in " ".join(pdf_tools.text(path, page=page).split()), page


@pytest.mark.parametrize("numbers", [
    {f"A derived number whose label is far too long for page 1, number {i}": 1.0 * i
     for i in range(9)},
    {f"Number {i}": 100.0 * i for i in range(120)},
], ids=["too wide", "too tall"])
def test_title_block_that_cannot_fit_is_an_error(numbers):
    """FR-16, FR-17, FR-21: a title block that does not fit page 1 is an error,
    PageTooLarge, so nothing is written; page 1 never grows. Here three columns of
    numbers too wide for the page even with the name shortened to "…", or 120 numbers,
    whose three columns of forty rows make a band taller than the page holds."""
    title = TitleBlock("Name", TODAY, "diamond", __version__, numbers)
    with pytest.raises(PageTooLarge, match="title block"):
        overview_page(_small_view, title)


def test_scale_maps_every_primitive():
    """FR-17: the overview's scaling multiplies every coordinate, radius and text size by
    the factor and keeps styles, arc angles, text anchors and angles, and marked groups."""
    items = [Line((10, 20), (30, 40), "dim"),
             Polyline([(0, 0), (10, 0), (10, 10)], "outline", closed=True),
             Circle((20, 0), 6, "outline"), Arc((2, 4), 6, 10, 80, "dim"),
             Text((4, 2), "73.0°", 6, anchor="middle", angle_deg=30.0)]
    assert [scale(i, 0.5) for i in items] == [
        Line((5, 10), (15, 20), "dim"),
        Polyline([(0, 0), (5, 0), (5, 5)], "outline", closed=True),
        Circle((10, 0), 3, "outline"), Arc((1, 2), 3, 10, 80, "dim"),
        Text((2, 1), "73.0°", 3, anchor="middle", angle_deg=30.0)]
    assert scale(Marked("DimX", items), 0.5) == Marked("DimX", [scale(i, 0.5) for i in items])
    for bad in (0, -1):
        with pytest.raises(ValueError):
            scale(items[0], bad)
