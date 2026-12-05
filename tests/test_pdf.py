# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDF writer and page layout tests (FR-17, FR-20, FR-21, FR-22, FR-23).

Sizes, text and rendering are checked with Poppler (tests/pdf_tools.py), not our code.
"""

import math
import re
from dataclasses import replace
from pathlib import Path

import pdf_tools
import pytest

from data.reference_frames import HW1, HW2
from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Polyline, Text, View,
                                        text_width)
from sabcad.drawing.sheet import STAY_NOTE, make_pdf
from sabcad.model import warning_line
from sabcad.params import by_name
from straight import straight_defaults
from sabcad.pdf.page import (
    MARGIN,
    MIN_TITLE_HEIGHT,
    TITLE_ROW,
    PageTooLarge,
    TitleBlock,
    _note_lines,
    _wrap,
    layout_page,
    overview_page,
    shortened_title,
    title_block_items,
    title_height,
    title_min_width,
)
from sabcad.pdf.writer import render_pdf
from sabcad.validate import check

PT = 72 / 25.4
OUT = Path(__file__).resolve().parent.parent / "tmp" / "test-output"


def _title(name="Test frame"):
    return TitleBlock(
        design_name=name,
        date="2026-12-01",
        layout="diamond",
        version="0.1.0",
        numbers={"stack": 551.24, "reach": 383.05, "wheelbase": 1001.96},
    )


def _box_view(width, height, name="side"):
    pts = [(0, 0), (width, 0), (width, height), (0, height)]
    return View(name, [Polyline(pts, "outline", closed=True)])


def _write(tmp_path, pages, name="out.pdf"):
    path = tmp_path / name
    path.write_bytes(render_pdf(pages))
    return path


def _streams(pdf_bytes):
    return re.findall(rb"stream\n(.*?)endstream", pdf_bytes, re.S)


def _segments(stream):
    """(x1, y1, x2, y2) of every `m` followed directly by `l` in a content stream."""
    num = rb"(-?[\d.]+)"
    pattern = num + rb" " + num + rb" m\s+" + num + rb" " + num + rb" l"
    return [tuple(float(v) for v in m) for m in re.findall(pattern, stream)]


def test_page_size_rule(tmp_path):
    """FR-21: page = content + 2 x 15 mm margins + 50 mm title block, whole mm."""
    page = layout_page([_box_view(1000, 600)], _title())
    assert (page.width_mm, page.height_mm) == (1030, 680)
    [(w, h)] = pdf_tools.page_sizes_pt(_write(tmp_path, [page]))
    # 1030 mm = 2919.685 pt, 680 mm = 1927.559 pt; pdfinfo prints 2 decimals
    # (2919.68, 1927.56), so compare with the exact value at the print precision.
    assert w == pytest.approx(1030 * PT, abs=0.01)
    assert h == pytest.approx(680 * PT, abs=0.01)


def test_page_size_rounds_up_and_gaps(tmp_path):
    """FR-21: views left to right with 15 mm gaps; each side rounded up to whole mm."""
    views = [_box_view(400.2, 300), _box_view(300, 500.01)]
    page = layout_page(views, _title())
    assert page.width_mm == math.ceil(400.2 + 15 + 300 + 2 * MARGIN)  # 746
    assert page.height_mm == math.ceil(500.01 + 2 * MARGIN + MIN_TITLE_HEIGHT)  # 581


def test_small_view_page_fits_title_block():
    """FR-20/FR-21: a tiny view still gets a page wide enough for its title block."""
    page = layout_page([_box_view(10, 10)], _title())
    assert page.width_mm > 10 + 2 * MARGIN
    assert page.width_mm == int(page.width_mm)
    for item in _flatten(page.items):
        xmin, _, xmax, _ = View("x", [item]).bbox()
        assert MARGIN - 1e-9 <= xmin and xmax <= page.width_mm - MARGIN + 1e-9


def test_content_clear_of_title_frame():
    """FR-20/FR-21: a view's lowest item does not touch the title block frame."""
    view = View("v", [Line((0, -10), (600, -10), "dim"), _box_view(600, 400).items[0]])
    page = layout_page([view], _title())
    frame = page.items[0]
    frame_top = max(y for _, y in frame.points)
    [dim] = [i for i in page.items if isinstance(i, Line) and i.style == "dim"]
    assert dim.a[1] == pytest.approx(MARGIN + MIN_TITLE_HEIGHT)  # bottom of the content
    assert frame_top <= dim.a[1] - 3


def test_title_block_text_inside_frame_without_overlap():
    """FR-20: with many numbers and a long name, title text stays in the frame and
    no two texts overlap."""
    numbers = {f"number_{i:02d}_label": 1000 * i + 0.04 for i in range(14)}
    title = TitleBlock("A rather long design name Ünïcode-ish", "2026-12-01",
                       "diamond", "0.1.0", numbers)
    page = layout_page([_box_view(10, 10)], title)
    frame = page.items[0]
    fx0, fy0, fx1, fy1 = View("f", [frame]).bbox()
    texts = [View("t", [i]).bbox() for i in _flatten(page.items) if isinstance(i, Text)
             and i.at[1] < MARGIN + MIN_TITLE_HEIGHT]
    assert len(texts) == 4 + 2 + 1 + 2 * 14  # info, ruler labels, note, numbers
    for x0, y0, x1, y1 in texts:
        assert fx0 < x0 and x1 < fx1 and fy0 < y0 and y1 < fy1
    for i, a in enumerate(texts):
        for b in texts[i + 1 :]:
            apart = a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
            assert apart, (a, b)


def _texts_inside_frame_apart(items):
    """FR-20: every text of a title block lies inside its frame (its first item) and no
    two texts overlap."""
    fx0, fy0, fx1, fy1 = View("f", [items[0]]).bbox()
    texts = [View("t", [i]).bbox() for i in _flatten(items) if isinstance(i, Text)]
    for x0, y0, x1, y1 in texts:
        assert fx0 < x0 and x1 < fx1 and fy0 < y0 and y1 < fy1
    for i, a in enumerate(texts):
        for b in texts[i + 1 :]:
            apart = a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
            assert apart, (a, b)


def _frame_top(items) -> float:
    return View("f", [items[0]]).bbox()[3]


def _left_texts(items, x0) -> list[str]:
    """The texts that start at the block's left padding, top to bottom: the four info lines,
    then the warning rows."""
    texts = [i for i in _flatten(items) if isinstance(i, Text) and i.anchor == "start"
             and i.at[0] == pytest.approx(x0 + 5)]
    return [t.text for t in sorted(texts, key=lambda t: -t.at[1])]


def test_title_block_warning_line():
    """FR-5, FR-20, FR-21: a design warning is one "Warning: <message>" line in the title
    block, inside its frame and clear of every other text, at 1:1 (3.5 mm text, ruler) and
    on the overview (FR-17: 3 mm text, scale bar). It never widens the block: it has a row
    of its own, under the info, scale and numbers rows, and the band grows by that row."""
    numbers = {f"number_{i:02d}_label": 1000 * i + 0.04 for i in range(14)}
    message = ("A design warning long enough to be wider than the title block's info and "
               "scale sections together, at either text size (cs_inset_bb).")
    title = TitleBlock("Test frame", "2026-12-01", "diamond", "0.1.0", numbers,
                       warnings=(message,))
    plain = replace(title, warnings=())
    for bar, size in ((None, 3.5), (5, 3.0)):
        width = title_min_width(title, bar, size)
        assert width == title_min_width(plain, bar, size)
        assert title_height(title, width, size) == MIN_TITLE_HEIGHT + TITLE_ROW
        items = title_block_items(title, MARGIN, MARGIN, width, bar, size)
        assert _left_texts(items, MARGIN)[4:] == ["Warning: " + message]
        _texts_inside_frame_apart(items)
        assert _frame_top(items) == pytest.approx(MARGIN + MIN_TITLE_HEIGHT + TITLE_ROW - 5)


def test_title_block_without_warnings_unchanged():
    """FR-20, FR-21: a title block without warnings is the same as before warnings
    existed: no warning line, its width set by its info, scale and numbers alone, and its
    band the 50 mm minimum while its numbers need no more than six rows."""
    title = _title()
    assert title.warnings == ()
    width = title_min_width(title)
    items = title_block_items(title, MARGIN, MARGIN, width)
    assert not [i for i in _flatten(items) if isinstance(i, Text) and "Warning" in i.text]
    assert title_height(title, width) == MIN_TITLE_HEIGHT == 50.0
    assert _frame_top(items) == pytest.approx(MARGIN + 45)


def _numbers(n):
    return {f"Number {i}": 100.0 * i for i in range(n)}


@pytest.mark.parametrize("n, warnings, rows, columns", [
    (3, 0, 6, 1), (18, 0, 6, 3), (19, 0, 7, 3), (21, 0, 7, 3), (22, 0, 8, 3), (40, 0, 14, 3),
    (3, 1, 7, 1), (20, 3, 10, 3),
], ids=lambda v: str(v))
def test_title_height_grows_by_rows(n, warnings, rows, columns):
    """FR-21, FR-5a: the band is 50 mm at minimum: six rows, which hold the info, the scale
    section and up to eighteen numbers in three columns of six. It grows by one 6 mm row
    for each row beyond those six: a row in every column once the numbers need it (they
    stay in three columns, which fit page 1's A4, FR-17), and a row per warning line, under
    the rest. The frame fills the band less its empty top 5 mm, and every text lies inside
    it, apart from the others, at 1:1 and on the overview."""
    assert (MIN_TITLE_HEIGHT, TITLE_ROW) == (50.0, 6.0)
    title = TitleBlock("Test", "2026-12-01", "diamond", "0.1.0", _numbers(n),
                       tuple(f"Warning number {i} (cs_inset_bb)." for i in range(warnings)))
    for bar, size in ((None, 3.5), (5, 3.0)):
        width = title_min_width(title, bar, size)
        height = title_height(title, width, size)
        assert height == MIN_TITLE_HEIGHT + TITLE_ROW * (rows - 6)
        items = title_block_items(title, MARGIN, MARGIN, width, bar, size)
        assert _frame_top(items) == pytest.approx(MARGIN + height - 5)
        _texts_inside_frame_apart(items)
        labels = [i for i in _flatten(items) if isinstance(i, Text)
                  and i.text.startswith("Number")]
        assert len(labels) == n
        assert len({round(i.at[0], 6) for i in labels}) == columns
        assert len({round(i.at[1], 6) for i in labels}) == min(n, rows - warnings)
        assert len(_left_texts(items, MARGIN)[4:]) == warnings


def test_warnings_wrap_to_the_block():
    """FR-21, FR-5: a warning line wider than the block wraps at word boundaries onto as
    many rows as it needs, each within the block's width less its 5 mm padding either side;
    it never widens the block. Each row is as full as the next word allows; read in order
    the rows are the line, and only its first says "Warning:". Each warning starts a row of
    its own, and the band grows by one row per row of text, at 1:1 and on the overview."""
    long = ("A design warning long enough to wrap onto several rows of the title block, "
            "however wide the block is at either text size, " * 3 + "(cs_inset_bb).")
    title = replace(_title(), warnings=(long, "A short one (b)."))
    plain = replace(title, warnings=())
    for bar, size in ((None, 3.5), (5, 3.0)):
        width = title_min_width(title, bar, size)
        assert width == title_min_width(plain, bar, size)
        items = title_block_items(title, MARGIN, MARGIN, width, bar, size)
        rows = _left_texts(items, MARGIN)[4:]
        assert rows[-1] == "Warning: A short one (b)."
        wrapped = rows[:-1]
        assert len(wrapped) >= 3
        assert " ".join(wrapped) == "Warning: " + long
        assert [r.startswith("Warning:") for r in wrapped] == [True] + [False] * len(wrapped[1:])
        for row, after in zip(wrapped, wrapped[1:]):
            assert text_width(row, size) <= width - 10
            assert text_width(row + " " + after.split()[0], size) > width - 10
        assert title_height(title, width, size) == title_height(plain, width, size) \
            + TITLE_ROW * len(rows)
        _texts_inside_frame_apart(items)


@pytest.mark.parametrize("message", ["", "   \t "], ids=["empty", "blank"])
def test_warning_without_text_is_an_error(message):
    """FR-5, FR-21: a design warning with no text is a programming error. It is never
    dropped silently nor shown as a bare "Warning:" row: the title block refuses it with a
    ValueError (not PageTooLarge, which is a problem with the design), and so does the
    wrapping itself, given no text."""
    title = replace(_title(), warnings=("A real one (a).", message))
    for refuse in (lambda: title_height(title, 300),
                   lambda: title_block_items(title, MARGIN, MARGIN, 300),
                   lambda: _wrap(message, 300, 3.5)):
        with pytest.raises(ValueError, match="no text") as err:
            refuse()
        assert err.type is ValueError


def test_warning_word_wider_than_the_block():
    """FR-21, FR-17: a warning word wider than the room for text, the block's width less
    its 5 mm padding either side, cannot wrap: PageTooLarge, naming the word's width and
    that room, never text over the frame. At 1:1 in a 200 mm block that room is 190 mm; on
    page 1 (267 mm, 3 mm text) it is 257 mm."""
    word = "W" * 120
    title = replace(_title(), warnings=(f"Too long {word} (cs_inset_bb).",))
    for width, size, room in ((200, 3.5, 190), (267, 3.0, 257)):
        with pytest.raises(PageTooLarge, match=re.escape(
                f"is {text_width(word, size):.0f} mm wide; the title block has {room} mm "
                f"for text inside its padding")):
            title_height(title, width, size)


def _small_overview(size):
    return View("v", [Line((0, 0), (1000, 0), "outline"), Text((0, 10), "WB", size)])


def test_wrapped_warning_rows_clear(tmp_path):
    """FR-5, FR-18 legibility, FR-21: a warning too long for its block wraps, and every row
    of it is checked as its first row is. On page 1 (A4, 3 mm text, the block 267 mm wide)
    and on a 1:1 page as narrow as its title block, the long warning takes several rows; all
    the warning rows read as the two warning lines, lie inside the frame, clear of other
    text and drawn lines, and are the block's last rows. A line drawn across a continuation
    row fails the check."""
    long = ("Butted seat stays overlap the seat tube by only 15.00 mm of their 16.00 mm "
            "diameter: their ends are open past it, so this warning, made long on purpose, "
            "must wrap " * 3 + "(ss_overlap, ss_top_style, seat_stay_od).")
    title = TitleBlock("Wrapped", "2026-12-02", "diamond", "0.1.0", _numbers(20),
                       (long, "The seat stays cross by 1.40 mm at the top (ss_overlap)."))
    lines = [warning_line(m) for m in title.warnings]
    box = View("box", [Marked("Box", _box_view(10, 10).items)])  # not a second frame
    one_to_one = layout_page([box], title)
    path = _write(tmp_path, [overview_page(_small_overview, title), one_to_one], "wrapped.pdf")
    streams = pdf_tools.content_streams(path.read_bytes())
    assert [len(_warning_rows(s)) > 3 for s in streams] == [True, True]
    _assert_warning_lines_clear(path, lines)

    text, (x, y), size = _warning_rows(streams[1])[1]
    assert not text.startswith("Warning")  # a continuation row
    crossed = replace(one_to_one, items=one_to_one.items + [
        Line((x, y + size / 2), (x + 30, y + size / 2), "dim")])
    with pytest.raises(AssertionError, match="crosses a line"):
        _assert_warning_lines_clear(_write(tmp_path, [crossed], "crossed.pdf"), lines)


HW_WARNING ="Warning: Chainstays overhang the BB shell faces by 2.98 mm (cs_inset_bb)."
A4_PT = (297 * PT, 210 * PT)


def _sheet(tmp_path, values, name):
    frame, problems = check(dict(values))
    assert not problems
    path = tmp_path / f"{name}.pdf"
    path.write_bytes(make_pdf(frame, values, "2026-12-02"))
    return path


def test_pdf_warning_on_every_page(tmp_path):
    """FR-5, FR-17, FR-20: the chainstay overhang warning is in the title block of every
    page of HW-1's sheet (Poppler reads it), and page 1 stays landscape A4. A design
    without warnings (the defaults) has no warning line."""
    path = _sheet(tmp_path, HW1["values"], "hw1")
    for page in (1, 2, 3, 4):
        assert HW_WARNING in pdf_tools.text(path, page), page
    assert pdf_tools.page_sizes_pt(path)[0] == pytest.approx(A4_PT, abs=0.01)
    assert "Warning:" not in pdf_tools.text(_sheet(tmp_path, straight_defaults(), "defaults"))


def _warning_rows(stream) -> list:
    """Every row of a page's warnings area, top to bottom, as (text, origin, size): the
    texts that start at the title block's left padding (5 mm inside its frame), less the
    four info lines above them and the stay note's rows below (_note_rows). Continuation
    rows of a wrapped warning are among them."""
    rows = _left_rows(stream)[4:]
    return rows[:len(rows) - len(_note_rows(stream))]


def _left_rows(stream) -> list:
    """Every row at the title block's left padding, top to bottom: (text, origin, size)."""
    x0 = pdf_tools.title_frame(stream)[0]
    left = [(text, origin, size) for tags, text, size, origin, _ in pdf_tools.text_runs(stream)
            if not tags and abs(origin[0] - (x0 + 5)) < 1e-3]
    return sorted(left, key=lambda run: -run[1][1])


def _note_rows(stream) -> list:
    """The rows of the stay note (FR-20) at the end of the block's left rows: the last rows
    that read as STAY_NOTE once joined; none on a page without it."""
    rows = _left_rows(stream)
    for k in range(1, len(rows) + 1):
        if " ".join(text for text, _, _ in rows[-k:]) == STAY_NOTE:
            return rows[-k:]
    return []


def _assert_warning_lines_clear(path, lines):
    """FR-5, FR-18 legibility, FR-21: on every page of the PDF, every row of the title
    block's warnings area (_warning_rows: wrapped continuation rows too) lies inside the
    frame, which spans the page inside its 15 mm margins, and overlaps no other text and no
    drawn line. Read in order, the rows are `lines`: each line starts a row with "Warning:"
    and goes on over the rows after it until the next does. The rows are a row (6 mm) apart
    and the block's last, under all its other text. Boxes from the content stream, as the
    label clearance tests make them (shrunk 0.2 mm)."""
    sizes = pdf_tools.page_sizes_pt(path)
    for stream, (w_pt, _) in zip(pdf_tools.content_streams(path.read_bytes()), sizes):
        x0, y0, x1, y1 = pdf_tools.title_frame(stream)
        assert (x0, y0, x1) == pytest.approx((MARGIN, MARGIN, w_pt / PT - MARGIN), abs=0.01)
        found = pdf_tools.text_runs(stream)
        paths = pdf_tools.stroked_paths(stream)
        rows = _warning_rows(stream)
        for text, origin, size in rows:
            quad = pdf_tools.run_quad(origin, 0, text_width(text, size), size, 0.2)
            for x, y in quad:
                assert x0 <= x <= x1 and y0 <= y <= y1, ("outside the frame", text)
            for _, other, other_size, other_origin, angle in found:
                if (other, other_origin) == (text, origin):
                    continue
                box = pdf_tools.run_quad(other_origin, angle,
                                         text_width(other, other_size), other_size, 0.2)
                assert not pdf_tools.overlap(quad, box), ("overlaps text", text, other)
            for tags, _, closed, pts in paths:
                for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                    assert not pdf_tools.overlap(quad, list(seg)), ("crosses a line", text, tags)
        texts = [text for text, _, _ in rows]
        assert not texts or texts[0].startswith("Warning:")
        starts = [i for i, text in enumerate(texts) if text.startswith("Warning:")]
        assert [" ".join(texts[a:b]) for a, b in zip(starts, starts[1:] + [len(texts)])] \
            == lines
        baselines = [y for _, (_, y), _ in rows]
        assert [a - b for a, b in zip(baselines, baselines[1:])] == pytest.approx(
            [TITLE_ROW] * (len(rows) - 1), abs=1e-3)
        notes = [origin for _, origin, _ in _note_rows(stream)]
        assert not rows or baselines[-1] == pytest.approx(
            min(origin[1] for tags, _, _, origin, _ in found
                if not tags and origin not in notes), abs=1e-3)


@pytest.mark.parametrize("ref", [HW1, HW2], ids=["HW-1", "HW-2"])
def test_pdf_warning_line_clear(tmp_path, ref):
    """FR-5, FR-18 legibility, FR-21: on every page of HW-1's and HW-2's sheets the warning
    line lies inside the title block's frame, clear of other text and drawn lines."""
    _assert_warning_lines_clear(_sheet(tmp_path, ref["values"], "sheet"), [HW_WARNING])


# The three warnings at once (FR-5, FR-5a): chainstays overhanging the BB shell, butted
# stays that overlap the seat tube by less than their diameter, and stays crossing.
THREE_WARNINGS = dict(straight_defaults(), cs_inset_bb=-3.0, ss_top_style="butted", ss_overlap=15.0)


def test_three_warnings_three_rows(tmp_path):
    """FR-5a, FR-21, FR-17: a design with all three warnings (inset -3, butted, overlap 15)
    has three warning rows in the title block of each of pages 1-3, one per warning, in
    check()'s order, each on one line, clear of every other text and drawn line inside the
    frame. The band grows by those rows: its twenty numbers take three columns of seven
    rows, so ten rows in all, 50 + 4 x 6 = 74 mm. Page 1 is exactly 297 x 210 mm; that its
    drawing fits above the band at a recomputed 1:N is test_overview_page's (this design is
    one of its cases)."""
    frame, problems = check(dict(THREE_WARNINGS))
    assert problems == []
    lines = [warning_line(w.message) for w in frame.warnings]
    assert [line[:28] for line in lines] == ["Warning: Chainstays overhang",
                                             "Warning: Butted seat stays o",
                                             "Warning: The seat stays cros"]
    path = _sheet(tmp_path, THREE_WARNINGS, "three-warnings")
    assert pdf_tools.page_sizes_pt(path)[0] == pytest.approx(A4_PT, abs=0.01)
    _assert_warning_lines_clear(path, lines)
    streams = pdf_tools.content_streams(path.read_bytes())
    for stream, band in zip(streams, (74.0, 80.0, 80.0)):  # pages 2 and 3: the stay note's row
        assert pdf_tools.title_frame(stream)[3] + 5 - MARGIN == pytest.approx(band, abs=1e-3)


def test_widest_overhang_warning_fits_page_1(tmp_path):
    """FR-5, FR-17-FR-21: the chainstay overhang warning at its widest still fits on one
    row. That is cs_inset_bb -20.00, its range's lower end, which is valid with HW-1's
    other values and gives "... by 20.00 mm ..." (Helvetica's digits are all one width, so
    no overhang gives a wider line). The seat stay tops' warnings are longer and wrap
    (test_wrapped_warning_rows_clear). Built through check(): page 1 is exactly 297 x 210
    mm, and on all three pages the line lies inside the title block's frame, clear of
    other text and drawn lines."""
    assert by_name("cs_inset_bb").minimum == -20
    path = _sheet(tmp_path, dict(HW1["values"], cs_inset_bb=-20.0), "longest")
    assert pdf_tools.page_sizes_pt(path)[0] == pytest.approx(A4_PT, abs=0.01)
    _assert_warning_lines_clear(
        path, ["Warning: Chainstays overhang the BB shell faces by 20.00 mm (cs_inset_bb)."])


def _flatten(items):
    for item in items:
        if hasattr(item, "items"):
            yield from _flatten(item.items)
        else:
            yield item


def test_ruler_is_100mm(tmp_path):
    """FR-20, FR-22: the scale ruler's line is 100 mm = 283.46 pt in PDF coordinates."""
    page = layout_page([_box_view(1000, 600)], _title())
    data = _write(tmp_path, [page]).read_bytes()
    [stream] = _streams(data)
    ruler = stream.split(b"/ScaleRuler BMC", 1)[1].split(b"EMC", 1)[0]
    x1, y1, x2, y2 = _segments(ruler)[0]
    assert math.hypot(x2 - x1, y2 - y1) == pytest.approx(283.46, abs=0.03)


def test_ruler_zero_label_at_ruler_start(tmp_path):
    """FR-20: the ruler's "0" label is centered under the ruler's start, as a reader
    (pdftotext -bbox) places it."""
    page = layout_page([_box_view(1000, 600)], _title())
    path = _write(tmp_path, [page])
    [stream] = _streams(path.read_bytes())
    ruler = stream.split(b"/ScaleRuler BMC", 1)[1].split(b"EMC", 1)[0]
    x1, y1, _, _ = _segments(ruler)[0]
    [zero] = [b for b in pdf_tools.word_boxes(path) if b[0] == "0"]
    _, xmin, ymin, xmax, _ = zero
    assert (xmin + xmax) / 2 == pytest.approx(x1, abs=0.2 * PT)  # within 0.2 mm
    assert ymin > page.height_mm * PT - y1  # below the ruler line (top-down y)


def test_stream_length_excludes_eol(tmp_path):
    """FR-23: each stream is `stream EOL <Length bytes> EOL endstream`; readers open it."""
    page = layout_page([_box_view(100, 60)], _title())
    data = render_pdf([page, page])
    for m in re.finditer(rb"/Length (\d+) >>\nstream\n", data):
        end = m.end() + int(m[1])
        assert data[end : end + len(b"\nendstream")] == b"\nendstream"
    path = tmp_path / "eol.pdf"
    path.write_bytes(data)
    assert len(pdf_tools.page_sizes_pt(path)) == 2


def test_drawn_lengths_exact(tmp_path):
    """FR-22: a drawn line keeps its model length within 0.01 mm."""
    a, b = (12.3456, 7.891), (512.3456, 307.891)
    length_mm = math.dist(a, b)
    page = layout_page([View("v", [Line(a, b, "center")])], _title())
    [stream] = _streams(_write(tmp_path, [page]).read_bytes())
    lengths = [math.hypot(x2 - x1, y2 - y1) / PT for x1, y1, x2, y2 in _segments(stream)]
    assert any(abs(n - length_mm) <= 0.01 for n in lengths)


def test_line_weights_and_dash(tmp_path):
    """FR-21: outline 0.35, center 0.25 dash-dot, dim 0.18 mm, all in pt."""
    items = [
        Line((0, 0), (100, 0), "outline"),
        Line((0, 10), (100, 10), "center"),
        Line((0, 20), (100, 20), "dim"),
    ]
    page = layout_page([View("v", items)], _title())
    [stream] = _streams(_write(tmp_path, [page]).read_bytes())
    widths = {round(float(w) / PT, 4) for w in re.findall(rb"(-?[\d.]+) w\b", stream)}
    assert {0.35, 0.25, 0.18} <= widths
    [dash] = re.findall(rb"\[([\d. ]+)\] 0 d", stream)
    assert [round(float(v) / PT, 4) for v in dash.split()] == [6, 1.5, 0.5, 1.5]


def test_note_and_title_present(tmp_path):
    """FR-20: note, design name, date, layout, version and numbers are on the page."""
    page = layout_page([_box_view(1000, 600)], _title())
    text = pdf_tools.text(_write(tmp_path, [page]))
    for wanted in [
        "Print at 100 % / actual size",
        "Test frame",
        "2026-12-01",
        "diamond",
        "0.1.0",
        "stack",
        "551.2",
        "383.1",
        "1002.0",
        "100 mm",
    ]:
        assert wanted in text, wanted


def test_page_too_large():
    """FR-21: a side over 5000 mm is an error."""
    with pytest.raises(PageTooLarge):
        layout_page([_box_view(5100, 100)], _title())
    with pytest.raises(PageTooLarge):
        layout_page([_box_view(100, 5000)], _title())


def test_non_latin1_name(tmp_path):
    """FR-20: characters outside Latin-1 become '?' and the PDF is valid."""
    page = layout_page([_box_view(1000, 600)], _title("Sample → 2"))
    path = _write(tmp_path, [page])
    assert pdf_tools.page_sizes_pt(path)
    assert "Sample ? 2" in pdf_tools.text(path)


def test_latin1_and_escapes(tmp_path):
    """FR-20: Latin-1 text and PDF string specials ( ) \\ survive to the reader."""
    page = layout_page([_box_view(1000, 600)], _title("Vélo (Ø) a\\b"))
    assert "Vélo (Ø) a\\b" in pdf_tools.text(_write(tmp_path, [page]))


def test_text_anchor_matches_reader(tmp_path):
    """FR-20 (legibility, no overlap): our Helvetica widths agree with Poppler's."""
    word = "".join(chr(c) for c in range(33, 127))
    items = [
        Text((500, 100), word, anchor="middle"),
        Text((500, 50), "Wheelbase", anchor="end"),
    ]
    page = layout_page([View("v", items)], _title())
    boxes = {w: (x0, x1) for w, x0, _, x1, _ in pdf_tools.word_boxes(_write(tmp_path, [page]))}
    mid = sum(boxes[word]) / 2 / PT
    end = boxes["Wheelbase"][1] / PT
    # Both anchors were at the same model x, so the reader's center and end agree.
    assert mid == pytest.approx(end, abs=0.05)


def test_latin1_anchor_matches_reader(tmp_path):
    """FR-20, FR-21: centered labels center correctly with Latin-1
    glyphs too: our widths for U+00A1..U+00FF (soft hyphen aside) agree with Poppler's,
    and the degree sign is 400/1000 em as in the Helvetica AFM."""
    from sabcad.drawing.primitives import text_width
    assert text_width("°", size=10) == pytest.approx(4.0)
    word = "".join(chr(c) for c in range(0xA1, 0x100) if c != 0xAD)
    items = [Text((500, 100), word, anchor="middle"),
             Text((500, 50), "Wheelbase", anchor="end")]
    page = layout_page([View("v", items)], _title())
    boxes = {w: (x0, x1) for w, x0, _, x1, _ in pdf_tools.word_boxes(_write(tmp_path, [page]))}
    mid = sum(boxes[word]) / 2 / PT
    end = boxes["Wheelbase"][1] / PT
    assert mid == pytest.approx(end, abs=0.05)


def test_winansi_glyphs_survive_and_match_reader(tmp_path):
    """FR-20, FR-17: WinAnsi's glyphs beyond Latin-1 (the euro, typographic quotes and
    dashes, and "…", which marks a shortened design name) reach the reader as written, and
    our widths for them agree with Poppler's: a centered run of them centers correctly."""
    from sabcad.drawing.primitives import text_width
    assert text_width("…", size=10) == pytest.approx(10.0)  # 1000/1000 em in the AFM
    word = "€‚ƒ„…†‡ˆ‰Š‹ŒŽ‘’“”•–—˜™š›œžŸ"
    items = [Text((500, 100), word, anchor="middle"),
             Text((500, 50), "Wheelbase", anchor="end")]
    page = layout_page([View("v", items)], _title("Name…"))
    path = _write(tmp_path, [page])
    assert "Name…" in pdf_tools.text(path)
    boxes = {w: (x0, x1) for w, x0, _, x1, _ in pdf_tools.word_boxes(path)}
    assert word in boxes
    mid = sum(boxes[word]) / 2 / PT
    end = boxes["Wheelbase"][1] / PT
    assert mid == pytest.approx(end, abs=0.05)


def test_arc_and_circle_segments(tmp_path):
    """FR-22: arcs/circles are polylines of <= 1 degree segments on the true radius,
    whose chords stray less than 0.01 mm from the curve."""
    r = 300.0
    items = [Circle((0, 0), r, "outline"), Arc((700, 0), r, 0, 90, "dim")]
    page = layout_page([View("v", items)], _title())
    [stream] = _streams(_write(tmp_path, [page]).read_bytes())
    point = rb"(-?[\d.]+) (-?[\d.]+) [ml]\n"
    paths = [
        [(float(x) / PT, float(y) / PT) for x, y in re.findall(point, p)]
        for p in re.findall(rb"((?:-?[\d.]+ -?[\d.]+ [ml]\n)+)[sS]\n", stream)
    ]
    curves = [p for p in paths if len(p) > 50]  # the frame and ruler are short paths
    assert len(curves) == 2
    # FR-21 layout puts the view's bbox corner (-r, -r) at (MARGIN, MARGIN + MIN_TITLE_HEIGHT).
    origin = (MARGIN + r, MARGIN + MIN_TITLE_HEIGHT + r)
    centers = [origin, (origin[0] + 700, origin[1])]
    max_chord = 2 * r * math.sin(math.radians(0.5))
    for pts, center in zip(curves, centers):
        assert all(abs(math.dist(p, center) - r) <= 0.001 for p in pts)
        steps = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        assert max(steps) <= max_chord + 1e-3
        assert r - math.sqrt(r * r - (max(steps) / 2) ** 2) <= 0.01  # sagitta
    assert len(curves[1]) - 1 >= 90


def test_turned_text_in_the_stream():
    """FR-18, FR-21: turned text is written as an upright rotation (text matrix Tm) from the
    start of its baseline, which the test reader reads back: at 90 degrees and anchored at
    its middle, it starts half its width below its anchor, at the view's bottom."""
    page = layout_page([View("v", [Text((0, 0), "540.0mm", anchor="middle", angle_deg=90)])],
                       _title())
    stream = pdf_tools.content_streams(render_pdf([page]))[0]
    [run] = [r for r in pdf_tools.text_runs(stream) if r[1] == "540.0mm"]
    _, _, size, (x, y), angle = run
    assert (size, angle) == (pytest.approx(3.5, abs=1e-4), pytest.approx(90, abs=1e-6))
    # The view's box is 3.5 mm left (the glyphs' top) and 0.875 mm right of the baseline.
    assert x == pytest.approx(MARGIN + 3.5, abs=1e-4)
    assert y == pytest.approx(MARGIN + MIN_TITLE_HEIGHT, abs=1e-4)  # the run starts at the bottom


@pytest.mark.parametrize("matrix, ok", [
    ("0.866 0.5 -0.5 0.866", True),  # 30 degrees
    ("1 0 0 -1", False),  # mirrored: upside-down glyphs
    ("1 0 0.5 1", False),  # sheared
    ("2 0 0 2", False),  # scaled
], ids=["rotation", "mirror", "shear", "scale"])
def test_text_reader_accepts_only_rotations(matrix, ok):
    """FR-18: the test reader takes a text matrix only if it is a pure rotation (c = -b,
    d = a, a^2 + b^2 = 1), so a mirrored, sheared or scaled label fails the tests."""
    stream = f"BT /F1 9.9213 Tf {matrix} 10 20 Tm (A) Tj ET"
    if ok:
        [(_, text, _, _, angle)] = pdf_tools.text_runs(stream)
        assert (text, angle) == ("A", pytest.approx(30, abs=0.01))
    else:
        with pytest.raises(AssertionError, match="not a rotation"):
            pdf_tools.text_runs(stream)


def test_text_reader_takes_whole_strings():
    """FR-18: a label whose text holds " ET" or escaped parentheses is read whole, and the
    marked-content tags around it are kept."""
    stream = r"/DimX BMC BT /F1 9.9213 Tf 1 2 Td (A ET \(B\) Tj ET) Tj ET EMC"
    [(tags, text, _, (x, y), angle)] = pdf_tools.text_runs(stream)
    assert (tags, text, angle) == (("DimX",), "A ET (B) Tj ET", 0)
    assert (x, y) == pytest.approx((1 / PT, 2 / PT))


def test_deterministic():
    """FR-21: the same input gives byte-identical output."""
    page = layout_page([_box_view(300, 200), _box_view(100, 100)], _title())
    assert render_pdf([page]) == render_pdf([page])


def test_renders():
    """FR-20, FR-23: a PDF of several pages from our writer (two 1:1 layout pages here)
    renders with pdftoppm; PNGs kept for visual inspection."""
    OUT.mkdir(parents=True, exist_ok=True)
    side = View(
        "side",
        [
            Polyline([(0, 0), (600, 0), (600, 400), (0, 400)], "outline", closed=True),
            Line((0, 200), (600, 200), "center"),
            Line((0, -10), (600, -10), "dim"),
            Circle((150, 150), 40, "outline"),
            Arc((450, 150), 60, 30, 150, "dim"),
            Text((300, 410), "Side elevation", anchor="middle"),
        ],
    )
    plan = View("plan", [Circle((0, 0), 20, "outline"), Text((0, -25), "plan", anchor="middle")])
    pages = [
        layout_page([side], _title("Sample → 2")),
        layout_page([plan], _title("Sample → 2")),
    ]
    pdf = OUT / "test_renders.pdf"
    pdf.write_bytes(render_pdf(pages))
    for old in OUT.glob("test_renders-*.png"):
        old.unlink()
    pngs = pdf_tools.render_png(pdf, OUT / "test_renders")
    assert len(pngs) == 2
    assert len(pdf_tools.page_sizes_pt(pdf)) == 2


# --- the product name on the page and in the document info ---------------------------------

PRODUCT = "Sketch-A-Bike CAD"


def test_title_block_fourth_line_names_the_product():
    """FR-20: the info block's fourth line is the product name and version, in the place
    of the old version row, on a single line."""
    items = title_block_items(_title(), MARGIN, MARGIN, 200)
    assert _left_texts(items, MARGIN) == ["Test frame", "Date: 2026-12-01",
                                          "Layout: diamond", f"{PRODUCT} 0.1.0"]


def test_title_block_height_unchanged():
    """FR-20: the product line adds no row: the band is the 50 mm minimum with the
    sample numbers, as before, on the 1:1 width and on the overview's."""
    for width in (title_min_width(_title()), 200, 267):
        assert title_height(_title(), width) == MIN_TITLE_HEIGHT


def test_title_block_long_name_does_not_wrap():
    """FR-20: a long design name and the product line each stay on one row of the info
    block (the block widens to hold them), and the band keeps its height."""
    title = _title("A rather long design name, quite long indeed")
    width = title_min_width(title)
    items = title_block_items(title, MARGIN, MARGIN, width)
    assert len(_left_texts(items, MARGIN)) == 4
    assert title_height(title, width) == MIN_TITLE_HEIGHT
    _texts_inside_frame_apart(items)


def test_title_block_label_clearance_holds_with_the_product_line():
    """FR-20: at the narrowest block the longer line fits inside the frame and clear of
    every other text, at 1:1 and on the overview."""
    for bar, size in ((None, 3.5), (5, 3.0)):
        title = _title()
        width = title_min_width(title, bar, size)
        _texts_inside_frame_apart(title_block_items(title, MARGIN, MARGIN, width, bar, size))


def test_page_1_is_still_a4(tmp_path):
    """FR-17: the product line leaves page 1 at 297 x 210 mm."""
    path = _sheet(tmp_path, straight_defaults(), "default")
    w, h = pdf_tools.page_sizes_pt(path)[0]
    assert (w / pdf_tools.PT, h / pdf_tools.PT) == pytest.approx((297.0, 210.0), abs=0.01)


def test_pdf_info_names_the_product(tmp_path):
    """FR-20: the document info, read by Poppler, has Sketch-A-Bike CAD as Creator and
    Producer; the first three object numbers and the page ids are unchanged."""
    page = layout_page([_box_view(1000, 600)], _title())
    data = render_pdf([page])
    path = _write(tmp_path, [page])
    out = pdf_tools._run("pdfinfo", str(path))
    assert re.search(rf"^Creator:\s+{PRODUCT}$", out, re.M)
    assert re.search(rf"^Producer:\s+{PRODUCT}$", out, re.M)
    assert b"/Root 1 0 R /Info 6 0 R" in data  # catalog, pages, font, page, content, info
    assert b"/Kids [4 0 R]" in data


# --- the stay note on pages 2 and 3 (FR-20, FR-21) ---------------------------------


def _band(stream) -> float:
    """The title block band's height, mm: its frame, the band's top 5 mm empty above it."""
    _, y0, _, y1 = pdf_tools.title_frame(stream)
    return y1 - y0 + 5.0


def _note_block(**changes) -> TitleBlock:
    return replace(_title(), numbers=_numbers(20), **changes)


def test_pages_2_and_3_carry_stay_note(tmp_path):
    """FR-20: pages 2 and 3 of the sheet carry the note that the stays are drawn center to
    center to the axle, as Poppler reads it (rejoined across its wrapped rows); page 1
    does not. Its wording is the one in the spec."""
    assert STAY_NOTE == ("Stays are drawn center to center to the axle; cut them to fit the "
                         "dropout (see the dropout view, page 3).")
    path = _sheet(tmp_path, straight_defaults(), "default")
    streams = pdf_tools.content_streams(path.read_bytes())
    rows = [[text for text, _, _ in _note_rows(s)] for s in streams]
    assert rows[0] == []
    assert [" ".join(r) for r in rows[1:3]] == [STAY_NOTE, STAY_NOTE]
    for page in (2, 3):
        assert " ".join(pdf_tools.text(path, page).split()).count("Stays are drawn") == 1
    assert "Stays are drawn" not in pdf_tools.text(path, 1)


def test_page_1_still_a4_with_the_note(tmp_path):
    """FR-17: the note leaves page 1 exactly 297 x 210 mm, with and without warnings."""
    for values in (straight_defaults(), THREE_WARNINGS):
        w, h = pdf_tools.page_sizes_pt(_sheet(tmp_path, values, "a4"))[0]
        assert (w / PT, h / PT) == pytest.approx((297.0, 210.0), abs=0.01)


def test_note_grows_band_by_exactly_one_row(tmp_path):
    """FR-21: the band is MIN_TITLE_HEIGHT + TITLE_ROW x (rows - MIN_ROWS), the note rows
    coming after the warnings, so the note adds just its own wrapped rows: one at the
    defaults on pages 2 and 3, and the same with all three warnings present. Page 1's band
    does not grow."""
    for values, base in ((straight_defaults(), 56.0), (THREE_WARNINGS, 74.0)):
        streams = pdf_tools.content_streams(_sheet(tmp_path, values, "band").read_bytes())
        assert _band(streams[0]) == pytest.approx(base, abs=1e-3)
        for stream in streams[1:3]:
            [row] = _note_rows(stream)  # one row
            assert _band(stream) == pytest.approx(base + TITLE_ROW, abs=1e-3)
    # the unit: the difference is the note's wrapped row count x TITLE_ROW, at any width
    for width in (250.0, 400.0, 1000.0):
        plain, noted = _note_block(), _note_block(notes=(STAY_NOTE,))
        rows = len(_note_lines(noted, width, 3.5))
        assert title_height(noted, width) - title_height(plain, width) == TITLE_ROW * rows
    three = _note_block(warnings=("a " * 30,) * 3)
    assert (title_height(replace(three, notes=(STAY_NOTE,)), 300.0) - title_height(three, 300.0)
            == TITLE_ROW * len(_note_lines(replace(three, notes=(STAY_NOTE,)), 300.0, 3.5)))


def test_note_never_widens_block():
    """FR-21: the note wraps to the block's width like a warning, so the block's minimum
    width is the same with and without it."""
    for bar, size in ((None, 3.5), (5, 3.0)):
        assert (title_min_width(_note_block(notes=(STAY_NOTE,)), bar, size)
                == title_min_width(_note_block(), bar, size))
    wide, narrow = _note_lines(_note_block(notes=(STAY_NOTE,)), 1000.0, 3.5), \
        _note_lines(_note_block(notes=(STAY_NOTE,)), 150.0, 3.5)
    assert len(wide) == 1 and len(narrow) > 1
    assert all(text_width(line, 3.5) <= 150.0 - 10.0 for line in narrow)
    assert " ".join(narrow) == STAY_NOTE


def test_note_wraps_like_a_warning():
    """FR-21: an unbreakable word in a note raises PageTooLarge, as in a warning."""
    title = _note_block(notes=("x" * 400,))
    with pytest.raises(PageTooLarge, match="wide; the title block has"):
        _note_lines(title, 300.0, 3.5)
    with pytest.raises(PageTooLarge):
        title_height(title, 300.0)


def test_empty_note_raises():
    """A note with no text is a programming error, as an empty warning is."""
    for note in ("", "   "):
        with pytest.raises(ValueError, match="no text"):
            _note_lines(_note_block(notes=(note,)), 300.0, 3.5)
        with pytest.raises(ValueError, match="no text"):
            title_height(_note_block(notes=(note,)), 300.0)


def test_note_is_plain(tmp_path):
    """FR-20: the note is plain text like the number rows, not the warnings' style: the
    same size, anchor and angle, no marked group, and the page has no color operators
    at all (the PDF is black on white)."""
    title = _note_block(warnings=("A warning.",), notes=(STAY_NOTE,))
    items = title_block_items(title, MARGIN, MARGIN, 400.0)
    texts = [i for i in items if isinstance(i, Text)]
    note = [t for t in texts if t.text in _note_lines(title, 400.0, 3.5)]
    number = next(t for t in texts if t.text == "Number 0")
    assert len(note) == 1 and type(note[0]) is Text
    assert (note[0].size, note[0].anchor, note[0].angle_deg) == (
        number.size, "start", number.angle_deg)
    path = _sheet(tmp_path, HW1["values"], "plain")
    for stream in pdf_tools.content_streams(path.read_bytes()):
        drawn = re.sub(pdf_tools.TEXT_OBJECT, "", stream.removeprefix("0 G 0 g\n"))
        assert not re.search(r"\b(rg|RG|g|G|k|K|sc|SC|scn|SCN)\b", drawn)
    for stream in pdf_tools.content_streams(path.read_bytes())[1:3]:
        [(tags, *_)] = [r for r in pdf_tools.text_runs(stream) if r[1] == _note_rows(stream)[0][0]]
        assert not tags


def test_note_rows_follow_warning_rows():
    """FR-21: the note rows start under the last warning row, one row apart, with no
    prefix, and the block's last rows."""
    title = _note_block(warnings=("One.", "Two."), notes=(STAY_NOTE,))
    width = 150.0
    items = title_block_items(title, MARGIN, MARGIN, width)
    ys = {t.text: t.at[1] for t in items if isinstance(t, Text) and t.at[0] == MARGIN + 5.0}
    warn = [ys["Warning: One."], ys["Warning: Two."]]
    lines = _note_lines(title, width, 3.5)
    assert len(lines) > 1 and not lines[0].startswith("Warning")
    assert [ys[line] for line in lines] == pytest.approx(
        [warn[1] - TITLE_ROW * (i + 1) for i in range(len(lines))])
    assert min(ys.values()) == ys[lines[-1]]
    assert MARGIN < ys[lines[-1]]


def test_note_does_not_leak_to_page_1():
    """FR-17: a title block without notes stays without them through shortened_title (which
    copies it with replace()), and the overview made from it has no note row; the sheet's
    page 1 is checked whole in test_pages_2_and_3_carry_stay_note."""
    title = _note_block()
    assert title.notes == ()
    assert shortened_title(title, 5, 3.0, 297.0 - 30).notes == ()
    long_name = replace(title, design_name="N" * 200)
    assert shortened_title(long_name, 5, 3.0, 297.0 - 30).notes == ()
    page = overview_page(_small_overview, title)
    assert not any(isinstance(i, Text) and "Stays are drawn" in i.text for i in page.items)


def test_note_labels_clear(tmp_path):
    """FR-18 legibility: on pages 2 and 3 every note row lies inside the frame, clear of
    every other text and drawn line, a row (6 mm) apart and the block's last rows, at the
    defaults, with three warnings and with the plate dropout; page 3 wrapped narrow too."""
    for name, values in (("defaults", straight_defaults()), ("three", THREE_WARNINGS),
                         ("plate", dict(straight_defaults(), rear_dropout="plate"))):
        path = _sheet(tmp_path, values, name)
        streams = pdf_tools.content_streams(path.read_bytes())
        for stream in streams[1:3]:
            x0, y0, x1, y1 = pdf_tools.title_frame(stream)
            found, paths, rows = (pdf_tools.text_runs(stream), pdf_tools.stroked_paths(stream),
                                  _note_rows(stream))
            assert rows
            for text, origin, size in rows:
                quad = pdf_tools.run_quad(origin, 0, text_width(text, size), size, 0.2)
                assert all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in quad), text
                for _, other, other_size, other_origin, angle in found:
                    if (other, other_origin) != (text, origin):
                        box = pdf_tools.run_quad(other_origin, angle,
                                                 text_width(other, other_size), other_size, 0.2)
                        assert not pdf_tools.overlap(quad, box), (text, other)
                for tags, _, closed, pts in paths:
                    for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                        assert not pdf_tools.overlap(quad, list(seg)), (text, tags)
            ys = [origin[1] for _, origin, _ in rows]
            assert ys == pytest.approx([ys[0] - TITLE_ROW * i for i in range(len(ys))])
            assert ys[-1] == pytest.approx(
                min(o[1] for tags, _, _, o, _ in found if not tags), abs=1e-3)


def test_note_with_plate_style(tmp_path):
    """FR-20: the plate dropout style (a wider page 3) still carries the note on page 3
    and on page 2."""
    path = _sheet(tmp_path, dict(straight_defaults(), rear_dropout="plate"), "plate")
    for stream in pdf_tools.content_streams(path.read_bytes())[1:3]:
        assert " ".join(t for t, _, _ in _note_rows(stream)) == STAY_NOTE
