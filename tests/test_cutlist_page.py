# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDF page 4, the cut list (FR-35): the sheet is four pages, page 4 A4 landscape with the
title block, the table of cut_list's rows and the note. The oracles are the rows' CSV (the
cells of `cut_list_csv`, read back with the csv module), Poppler's page sizes and words, and
the content streams read by tests/pdf_tools.py, none of it our layout code."""

import csv
import io
import re
from collections import Counter

import pdf_tools
import pytest
from dropout_frames import values as values_of

from sabcad import __version__
from sabcad.cutlist import cut_list, cut_list_csv
from sabcad.drawing.primitives import text_width
from sabcad.drawing.bends import bend_table_view
from sabcad.drawing.rear import rear_views
from sabcad.drawing.sheet import STAY_NOTE, make_pdf, title_numbers
from sabcad.drawing.side import side_view
from sabcad.outputs import check_pdf
from sabcad.pdf.page import (
    MARGIN,
    OVERVIEW_TEXT,
    TitleBlock,
    cutlist_page,
    layout_page,
    overview_page,
)
from sabcad.pdf.writer import render_pdf
from sabcad.solve import solve

PT = pdf_tools.PT
A4 = (297.0, 210.0)
NOTE = ("Lengths along the tube's centre line; no cutting allowance. Long point: the "
        "farthest point of a mitred end.")
TWICE = dict(
    chainstay_bend1_pos=150.0, chainstay_bend1_offset=20.0, chainstay_bend1_plane=0.0,
    chainstay_bend1_radius=150.0, chainstay_bend2_pos=300.0, chainstay_bend2_offset=-12.0,
    chainstay_bend2_plane=90.0, chainstay_bend2_radius=120.0,
    seat_stay_bend1_pos=150.0, seat_stay_bend1_offset=15.0, seat_stay_bend1_plane=0.0,
    seat_stay_bend1_radius=200.0, seat_stay_bend2_pos=350.0, seat_stay_bend2_offset=-10.0,
    seat_stay_bend2_plane=90.0, seat_stay_bend2_radius=200.0,
    fork_blade_bend1_pos=60.0, fork_blade_bend1_offset=12.0, fork_blade_bend1_plane=90.0,
    fork_blade_bend1_radius=150.0, fork_blade_bend2_pos=200.0, fork_blade_bend2_offset=-10.0,
    fork_blade_bend2_plane=0.0, fork_blade_bend2_radius=150.0)
TAPERED = dict(
    top_tube_taper_od=24.0, top_tube_taper_length=300.0,
    down_tube_taper_od=26.0, down_tube_taper_length=300.0,
    seat_tube_taper_od=24.0, seat_tube_taper_length=250.0,
    chainstay_taper_od=16.0, chainstay_taper_length=250.0,
    seat_stay_taper_od=12.5, seat_stay_taper_length=300.0,
    fork_blade_taper_od=14.0, fork_blade_taper_length=250.0,
    steerer_taper_od=24.0, steerer_taper_length=100.0,
    head_tube_taper_od=44.0, head_tube_taper_length=60.0)
CASES = {"default": {}, "bent twice and tapered": {**TWICE, **TAPERED}}


def build(changes, tmp_path):
    values = values_of(**changes)
    frame = solve(values)
    path = tmp_path / "sheet.pdf"
    path.write_bytes(make_pdf(frame, values, "2026-12-04"))
    return frame, values, path


@pytest.fixture(params=list(CASES))
def sheet(request, tmp_path):
    frame, values, path = build(CASES[request.param], tmp_path)
    return frame, values, path, pdf_tools.content_streams(path.read_bytes())


def table_runs(stream):
    """The text runs of page 4 above its title block: (text, size, (x, y))."""
    top = pdf_tools.title_frame(stream)[3]
    return [(t, size, origin) for _, t, size, origin, _ in pdf_tools.text_runs(stream)
            if origin[1] > top]


def csv_cells(frame, values):
    return list(csv.reader(io.StringIO(cut_list_csv(cut_list(frame, values)))))


def test_four_pages_page_four_a4_landscape(sheet):
    """FR-17, FR-35: the sheet is one PDF of four pages; page 4 is A4 landscape, 297 x 210 mm."""
    _, _, path, _ = sheet
    check_pdf(path, 4)
    sizes = pdf_tools.page_sizes_pt(path)
    assert len(sizes) == 4
    assert (sizes[3][0] / PT, sizes[3][1] / PT) == pytest.approx(A4, abs=0.01)


def test_pages_one_to_three_unchanged(sheet):
    """FR-17, FR-22, FR-35: pages 1 to 3 are what the three-page sheet was: the overview and
    the two 1:1 pages built on their own from the drawing code, the same content streams
    byte for byte and the same page sizes; page 4 comes after them."""
    frame, v, path, streams = sheet
    title = TitleBlock(v["design_name"], "2026-12-04", frame.layout, __version__,
                       title_numbers(frame.numbers), tuple(w.message for w in frame.warnings))
    noted = TitleBlock(v["design_name"], "2026-12-04", frame.layout, __version__,
                       title_numbers(frame.numbers), tuple(w.message for w in frame.warnings),
                       (STAY_NOTE,))
    table = bend_table_view(frame)  # the bend table stands on page 3 of a bent design
    alone = render_pdf([
        overview_page(lambda size: side_view(frame, bb_shell_od=v["bb_shell_od"],
                                             text_size=size), title),
        layout_page([side_view(frame, bb_shell_od=v["bb_shell_od"])], noted),
        layout_page([*rear_views(
            frame, rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
            bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"],
            ss_top_style=v["ss_top_style"], ss_cap_angle=v["ss_cap_angle"],
            rear_dropout=v["rear_dropout"]), *([table] if table else [])], noted)])
    assert streams[:3] == pdf_tools.content_streams(alone)
    boxes = re.findall(rb"/MediaBox \[[^\]]*\]", path.read_bytes())
    assert boxes[:3] == re.findall(rb"/MediaBox \[[^\]]*\]", alone)


def test_page_four_has_every_value_and_the_note(sheet):
    """FR-35: page 4 has the header and every row's cells (Poppler's words, each as often as
    the cells use it), the rows in order down the page, and the note verbatim, below the
    table and above the title block."""
    frame, values, path, streams = sheet
    cells = csv_cells(frame, values)
    words = Counter(w for w, *_ in pdf_tools.word_boxes(path, 4))
    want = Counter(word.replace("→", "->")  # Helvetica has no arrow: the sheet draws "->"
                   for line in cells for cell in line for word in cell.split())
    for word, n in want.items():
        assert words[word] >= n, word
    assert NOTE in " ".join(pdf_tools.text(path, 4).split())
    runs = table_runs(streams[3])
    left = min(x for _, _, (x, _) in runs)
    top_of = {}  # each row's name: the highest baseline at the table's left edge
    for line in cells[1:]:
        top_of[line[0]] = max(y for t, _, (x, y) in runs if x < left + 1 and t == line[0])
    order = [top_of[line[0]] for line in cells[1:]]
    assert order == sorted(order, reverse=True)  # build order, top to bottom
    [note_y] = [y for t, _, (_, y) in runs if t.startswith("Lengths")]
    assert pdf_tools.title_frame(streams[3])[3] < note_y < min(order)


def test_title_block_on_page_four(sheet):
    """FR-20, FR-35: page 4 carries the title block: name, date, layout, version and the
    derived numbers."""
    frame, values, path, _ = sheet
    text = pdf_tools.text(path, 4)
    for s in (values["design_name"], "Date: 2026-12-04", f"Layout: {frame.layout}",
              f"Sketch-A-Bike CAD {__version__}", "Wheelbase"):
        assert s in text, s


def test_numbers_align_and_text_is_legible(sheet):
    """FR-21, FR-35: no table text is smaller than the title block's, and the number
    columns are right-aligned: the C-C, cut length and twist figures share three right
    edges at most, the quantities one."""
    _, _, _, streams = sheet
    stream = streams[3]
    frame_top = pdf_tools.title_frame(stream)[3]
    title_sizes = {size for _, _, size, origin, _ in pdf_tools.text_runs(stream)
                   if origin[1] <= frame_top}
    assert title_sizes and all(abs(t - OVERVIEW_TEXT) < 1e-3 for t in title_sizes)
    runs = table_runs(stream)
    assert min(size for _, size, _ in runs) >= OVERVIEW_TEXT - 1e-3
    edges = {round(x + text_width(t, size), 2) for t, size, (x, _) in runs
             if re.fullmatch(r"-?\d+\.\d", t)}
    assert 1 <= len(edges) <= 3, edges
    qty = {round(x + text_width(t, size), 2) for t, size, (x, _) in runs
           if re.fullmatch(r"\d", t)}
    assert len(qty) == 1, qty


def test_clearance(sheet):
    """FR-21, FR-35: nothing is clipped or touching. Every table text lies inside the 15 mm
    margins and above the title block's frame, no two texts overlap, and no rule of the
    table passes through a text."""
    _, _, _, streams = sheet
    stream = streams[3]
    y1 = pdf_tools.title_frame(stream)[3]
    runs = table_runs(stream)
    quads = [pdf_tools.run_quad(origin, 0, text_width(t, size), size, 0.2)
             for t, size, origin in runs]
    for (t, _, _), quad in zip(runs, quads):
        assert all(MARGIN <= x <= A4[0] - MARGIN and y1 < y <= A4[1] - MARGIN
                   for x, y in quad), t
    for i in range(len(quads)):
        for j in range(i + 1, len(quads)):
            assert not pdf_tools.overlap(quads[i], quads[j]), (runs[i][0], runs[j][0])
    rules = [pts for _, _, closed, pts in pdf_tools.stroked_paths(stream)
             if not closed and min(y for _, y in pts) > y1]
    assert rules  # the table has rules
    for pts in rules:
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            wide = [(ax, ay - 0.1), (bx, by - 0.1), (bx, by + 0.1), (ax, ay + 0.1)]
            for (t, _, _), quad in zip(runs, quads):
                assert not pdf_tools.overlap(quad, wide), t


def test_widest_case_fits(tmp_path):
    """FR-35: with every bent tube bent twice and every tube tapered, each bend's range is on
    the page, and the table and the note fit above the title block."""
    frame, values, path = build({**TWICE, **TAPERED}, tmp_path)
    rows = cut_list(frame, values)
    bent = [r for r in rows if r.bends]
    assert len(bent) == 3 and all(len(r.bends) == 2 for r in bent)
    runs = table_runs(pdf_tools.content_streams(path.read_bytes())[3])
    for r in bent:
        assert any(all(f"{s:.1f}–{e:.1f}" in t for s, e in r.bends) for t, _, _ in runs), r.tube


def test_a_long_cell_wraps_within_its_column():
    """FR-35: a Bends cell too long for the page wraps at its spaces onto more lines of its
    own cell, inside the margins, with the text still the title block's size."""
    ranges = "; ".join(f"{100.0 * k:.1f}–{100.0 * k + 40:.1f}" for k in range(1, 9))
    header = ["Tube", "Qty", "Size", "Taper", "C-C (mm)", "Cut length (mm)", "End A", "End B",
              "Twist (deg)", "Bends"]
    row = ["Chainstay", "2", "Ø22.2->16.0×0.8", "dropout over 250.0 mm", "423.0", "372.6",
           "square at tang", "mitre 83.1° to Ø38.0", "—", ranges]
    title = TitleBlock("x", "2026-12-04", "diamond", __version__, {})
    page = cutlist_page(header, [row], {1, 4, 5, 8}, NOTE, title)
    streams = pdf_tools.content_streams(render_pdf([page]))
    cells = [(t, o) for t, _, o in table_runs(streams[0]) if re.match(r"\d+\.\d–", t)]
    assert len({y for _, (_, y) in cells}) >= 2
    assert " ".join(t for t, _ in sorted(cells, key=lambda c: -c[1][1])) == ranges
    for t, (x, _) in cells:
        assert x + text_width(t, OVERVIEW_TEXT) <= A4[0] - MARGIN + 1e-6


def parallel_top_tube():
    """The default frame with its top tube turned to lie along the seat tube, so its seat
    end has no mitre. Built directly: no valid design is asked for, the cut list must just
    not fail on one."""
    import math
    from dataclasses import replace

    values = values_of()
    frame = solve(values)
    nodes = dict(frame.nodes)
    seat = next(t for t in frame.tubes if t.name == "seat_tube")
    top = next(t for t in frame.tubes if t.name == "top_tube")
    axis = [p - q for p, q in zip(nodes[seat.end], nodes[seat.start])]
    length = math.dist(nodes[top.start], nodes[top.end])
    norm = math.sqrt(sum(c * c for c in axis))
    nodes[top.end] = tuple(p + length * c / norm for p, c in zip(nodes[top.start], axis))
    return replace(frame, nodes=nodes), values


def test_an_undefined_mitre_is_marked_not_an_error():
    """FR-35: a tube nearly parallel to its receiver has no mitre: its End says so, its Cut
    length and its twist are "—", and every other row and cell is computed as usual."""
    frame, values = parallel_top_tube()
    rows = {r.tube: r for r in cut_list(frame, values)}
    top = rows["Top tube"]
    assert top.end_a == "mitre undefined (nearly parallel to Ø28.6)"
    assert top.cut is None and top.twist is None
    assert top.end_b.startswith("mitre ")  # the other end is as usual
    assert rows["Seat tube"].cut is not None and rows["Down tube"].twist is not None
    line = next(c for c in csv_cells(frame, values) if c[0] == "Top tube")
    assert line[5] == "—" and line[8] == "—" and line[6] == top.end_a


def test_a_sheet_is_made_with_an_undefined_mitre():
    """FR-35: make_pdf of such a frame is four pages; page 4 says the mitre is undefined and
    its Cut length is a dash."""
    frame, values = parallel_top_tube()
    data = make_pdf(frame, values, "2026-12-04")
    assert len(pdf_tools.content_streams(data)) == 4
    texts = [t for t, _, _ in table_runs(pdf_tools.content_streams(data)[3])]
    assert any("undefined" in t for t in texts) and any("parallel" in t for t in texts)


def test_a_seat_stay_nearly_parallel_to_its_receiver_still_has_its_top():
    """FR-35: a seat stay lying along its receiver (built directly) has a cap or square top
    from its tip, which needs no mitre: cut_list returns every row and the stay's End B is
    that text, never an error."""
    import math
    from dataclasses import replace

    values = values_of()
    frame = solve(values)
    nodes = dict(frame.nodes)
    stay = next(t for t in frame.tubes if t.name == "seat_stay_l")
    seat = next(t for t in frame.tubes if t.name == "seat_tube")
    axis = [p - q for p, q in zip(nodes[seat.end], nodes[seat.start])]
    length = math.dist(nodes[stay.start], nodes[stay.end])
    norm = math.sqrt(sum(c * c for c in axis))
    nodes[stay.start] = tuple(p + length * c / norm for p, c in zip(nodes[stay.end], axis))
    rows = {r.tube: r for r in cut_list(replace(frame, nodes=nodes), values)}
    assert len(rows) == 8
    end_b = rows["Seat stay"].end_b
    assert end_b == "square" or end_b.startswith("cap ")
