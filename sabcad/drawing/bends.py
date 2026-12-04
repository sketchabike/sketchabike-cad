# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The bend table of page 3 (FR-19, FR-21): one row for each bend point of each bent tube.

Columns: the tube, the bend point's number, its position (the input: mm from the dropout node
along the chord), where its arc starts and ends (mm from the dropout node along the tube, the
developed distance), its offset, plane, radius and turn, and the tube's developed and chord
lengths (so the chord, `chord_length:*`, is shown here and not in the title block). The cut
list reuses `bend_rows`.

A wrap-around seat stay (sabcad.wrap) is one tube: its bends below the wrap are numbered as
any, and then come its two join arcs and its ring ("Join 1", "Ring", "Join 2", in order along
the tube from the left dropout node), whose radius and turn are their own and which have no
position, offset, plane or chord (blank, "-"): they are given by the wrap, not by bend inputs.
The developed distances run along the whole tube.
"""

import math
from dataclasses import dataclass

from sabcad.curves import path_of
from sabcad.drawing.primitives import Line, Marked, Text, View, text_width
from sabcad.model import Frame
from sabcad.tube_shape import Arc
from sabcad.wrap import tube_wrap

# The tubes with bends, in table order: (tube, its name in the table, its tag).
TUBES = (("chainstay_l", "Chainstay", "Chainstay"),
         ("seat_stay_l", "Seat stay", "SeatStay"),
         ("fork_blade_l", "Fork blade", "ForkBlade"))
HEADING = ("Tube", "Pt", "Pos", "Arc start", "Arc end", "Offset", "Plane", "Radius", "Turn",
           "Developed", "Chord")
NOTE = "Bends: mm from the dropout node along the tube (arcs), degrees"
ROW = 6.0  # mm between rows' baselines
GAP = 6.0  # mm between columns
VERTEX_TOLERANCE = 1e-6  # mm: an arc belongs to the bend whose vertex it is round


@dataclass(frozen=True)
class BendRow:
    """One bend point of a tube. `arc_start`, `arc_end` and `turn` (degrees) are None for a
    bend whose two legs are straight on (no arc). For a wrap-around seat stay's join or ring the
    `point` is "Join 1", "Ring" or "Join 2", and the position, offset, plane and chord are None
    (as the chord of every row of that tube)."""

    tube: str
    point: int | str
    pos: float | None
    arc_start: float | None
    arc_end: float | None
    offset: float | None
    plane: float | None
    radius: float
    turn: float | None
    developed: float
    chord: float | None


def bend_rows(frame: Frame) -> list[BendRow]:
    """The rows of the bend table: each bend of each left tube, in position order; a
    wrap-around seat stay's then its join, ring and other join."""
    rows = []
    for name, _, _ in TUBES:
        tube = next((t for t in frame.tubes if t.name == name), None)
        if tube is None or not (tube.bends or tube.wrap_radius):
            continue
        path = path_of(frame.nodes, tube)
        developed = frame.numbers[f"tube_length:{name}"]
        pieces, wrap = path.pieces, None
        a, b = frame.nodes[tube.end], frame.nodes[tube.start]
        if tube.wrap_radius:  # the bends are the left stay's, measured along its chord to V
            wrap = tube_wrap(frame.nodes, tube)
            pieces, b = path.pieces[:(len(path.pieces) - 1) // 2], wrap.corner
        chord = math.dist(a, b)
        axis = [(q - p) / chord for p, q in zip(a, b)]
        arcs, s = [], 0.0  # (vertex's place along the chord, start, end, turn in degrees)
        for piece in pieces:
            if isinstance(piece, Arc) and not (wrap and piece is pieces[-1] and wrap.left_join):
                tangent = piece.radius * math.tan(piece.angle / 2)
                vertex = [p + tangent * d for p, d in zip(piece.start, piece.start_dir)]
                along = sum((v - p) * c for v, p, c in zip(vertex, a, axis))
                arcs.append((along, s, s + piece.length, math.degrees(piece.angle)))
            s += piece.length
        for k, bend in enumerate(sorted(tube.bends, key=lambda x: x.pos), 1):
            arc = next((x for x in arcs if abs(x[0] - bend.pos) < VERTEX_TOLERANCE), None)
            rows.append(BendRow(
                name, k, bend.pos, arc and arc[1], arc and arc[2], bend.offset, bend.plane,
                bend.radius, arc and arc[3], developed, None if wrap else
                frame.numbers[f"chord_length:{name}"]))
        if wrap:
            rows += _wrap_rows(name, path, wrap, developed)
    return rows


def _wrap_rows(name: str, path, wrap, developed: float) -> list[BendRow]:
    """The rows of a wrap's join, ring and other join: the arcs of the path after the left
    stay's, each with its developed start and end and its radius and turn."""
    half = (len(path.pieces) - 1) // 2  # the ring's index in the path's pieces
    labels = ({half - 1: "Join 1"} if wrap.left_join else {}) | {half: "Ring"} \
        | ({half + 1: "Join 2"} if wrap.right_join else {})
    rows = []
    for i, label in sorted(labels.items()):
        start = sum(p.length for p in path.pieces[:i])
        piece = path.pieces[i]
        rows.append(BendRow(name, label, None, start, start + piece.length, None, None,
                            piece.radius, math.degrees(piece.angle), developed, None))
    return rows


def _cells(row: BendRow) -> list[str]:
    label = next(label for name, label, _ in TUBES if name == row.tube)

    def num(x):
        return "-" if x is None else f"{x:.1f}"

    return [label, str(row.point), num(row.pos), num(row.arc_start), num(row.arc_end),
            num(row.offset), num(row.plane), num(row.radius), num(row.turn),
            num(row.developed), num(row.chord)]


def bend_table_view(frame: Frame) -> View | None:
    """The bend table as a view (text on a baseline pitch of ROW, columns GAP apart, the
    tube column left-aligned and the others right-aligned), None when no tube bends."""
    rows = bend_rows(frame)
    if not rows:
        return None
    table = [list(HEADING)] + [_cells(r) for r in rows]
    widths = [max(text_width(line[i]) for line in table) for i in range(len(HEADING))]
    lefts = [0.0]
    for w in widths[:-1]:
        lefts.append(lefts[-1] + w + GAP)
    total = lefts[-1] + widths[-1]
    top = ROW * len(table)

    def line_of(cells: list[str], y: float) -> list:
        return [Text((x, y), c) if i == 0 else Text((x + widths[i], y), c, anchor="end")
                for i, (x, c) in enumerate(zip(lefts, cells))]

    items = [Marked("BendTableNote", [Text((0.0, top + ROW), NOTE)]),
             Marked("BendTableHeading", line_of(table[0], top)),
             Marked("OutlineBendTable", [Line((0.0, top - 2.0), (total, top - 2.0), "outline")])]
    tags = {name: tag for name, _, tag in TUBES}
    for i, (row, cells) in enumerate(zip(rows, table[1:]), 1):
        items.append(Marked(f"BendRow{tags[row.tube]}{str(row.point).replace(' ', '')}",
                            line_of(cells, top - i * ROW)))
    return View("bend_table", items)
