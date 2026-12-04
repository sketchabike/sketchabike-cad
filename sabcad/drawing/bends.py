# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The bend table of page 3 (FR-19, FR-21): one row for each bend point of each bent tube.

Columns: the tube, the bend point's number, its position (the input: mm from the dropout node
along the chord), where its arc starts and ends (mm from the dropout node along the tube, the
developed distance), its offset, plane, radius and turn, and the tube's developed and chord
lengths (so the chord, `chord_length:*`, is shown here and not in the title block). The cut
list reuses `bend_rows`.
"""

import math
from dataclasses import dataclass

from sabcad.curves import path_of
from sabcad.drawing.primitives import Line, Marked, Text, View, text_width
from sabcad.model import Frame
from sabcad.tube_shape import Arc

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
    bend whose two legs are straight on (no arc)."""

    tube: str
    point: int
    pos: float
    arc_start: float | None
    arc_end: float | None
    offset: float
    plane: float
    radius: float
    turn: float | None
    developed: float
    chord: float


def bend_rows(frame: Frame) -> list[BendRow]:
    """The rows of the bend table: each bend of each left tube, in position order."""
    rows = []
    for name, _, _ in TUBES:
        tube = next((t for t in frame.tubes if t.name == name), None)
        if tube is None or not tube.bends:
            continue
        path = path_of(frame.nodes, tube)
        a, b = frame.nodes[tube.end], frame.nodes[tube.start]
        chord = math.dist(a, b)
        axis = [(q - p) / chord for p, q in zip(a, b)]
        arcs, s = [], 0.0  # (vertex's place along the chord, start, end, turn in degrees)
        for piece in path.pieces:
            if isinstance(piece, Arc):
                tangent = piece.radius * math.tan(piece.angle / 2)
                vertex = [p + tangent * d for p, d in zip(piece.start, piece.start_dir)]
                along = sum((v - p) * c for v, p, c in zip(vertex, a, axis))
                arcs.append((along, s, s + piece.length, math.degrees(piece.angle)))
            s += piece.length
        for k, bend in enumerate(sorted(tube.bends, key=lambda x: x.pos), 1):
            arc = next((x for x in arcs if abs(x[0] - bend.pos) < VERTEX_TOLERANCE), None)
            rows.append(BendRow(
                name, k, bend.pos, arc and arc[1], arc and arc[2], bend.offset, bend.plane,
                bend.radius, arc and arc[3], frame.numbers[f"tube_length:{name}"],
                frame.numbers[f"chord_length:{name}"]))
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
        items.append(Marked(f"BendRow{tags[row.tube]}{row.point}",
                            line_of(cells, top - i * ROW)))
    return View("bend_table", items)
