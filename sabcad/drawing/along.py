# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The stays drawn along themselves (PRD FR-19a): a stay pair's view square onto its own plane,
so the stays' lengths and spacings are true, drawn beside the side view.

A pair mirrors itself across the center plane, so its two chords are coplanar. The plane holds
the pair's side-view stay line and the y axis. With A the dropout node and d = (dx, 0, dz) the
unit side-view direction of the line to the pair's far node, a model point P is drawn at

    A_side + ((P - A) . d) d2 + (D + (Y0 - P_y)) n

where d2 = (dx, dz) is the side-view direction, n the unit normal to it on the view's side, Y0
the left dropout node's y, and D the offset that keeps the whole view ALONG_CLEAR from the side
view. The rider's left stay (+y) is the nearer to the side view. The map is linear (plus the
fixed shift), so bent, tapered and wrap-around stays are drawn by the machinery of the side view
and the plan (sabcad.drawing.side), through it.

The view is dimensioned on the far side of the stays from the side view: its length, spacings and
bend stations (_dimensions). D counts them: it is found exactly (clear_offset), not by search.
"""

import math
from dataclasses import replace
from typing import Callable

from sabcad.drawing.dims import linear_dim, mm_label, upright
from sabcad.drawing.primitives import (TEXT_SIZE, Arc, Circle, Line, Marked, Point, Polyline,
                                       Text, View, arc_points, text_box, text_width, translate)
from sabcad.drawing.rear import TRUE_LABEL_GAP
from sabcad.drawing.side import _Body, _outline, _tube_body, end_stop
from sabcad.dropouts import CUT_TO_FIT, PLATE_LENGTH, end_length, plate_mid
from sabcad.model import Frame
from sabcad.tire import tire_section
from sabcad.wrap import tube_wrap

OLD_TICK = 10.0  # mm: each O.L.D. tick at a cut_to_fit rear's axle line, square to it (FR-11)
AXLE_OVERHANG = 10.0  # mm: that axle line runs this far past each tick
ALONG_CLEAR = 30.0  # mm: every item of an along view this far from every item of the side view
# The stacked length and station rows' spacing, and the first row's distance from the stay's
# geometry: the smallest at which every tab's labels clear at its whole-drawing view (FR-28,
# tests/test_tabs_fit.py).
ALONG_STEP = 30.0
ALONG_FIRST = 38.0  # mm: the dropout spacing's line this far behind the dropout end, for its label
ALONG_LABEL_GAP = 10.0  # an in-line label this far from its dimension line's end
LABEL_MIN_PX = 9.0  # a label is shown at least this tall on screen (FR-28)
LABEL_APART_PX = 2.0  # screen px: the least gap between two station labels
EXT_CLEAR_PX = 2.0  # screen px: an outer label's extra room beyond the extension lines' overshoot
ALONG_LABEL_SIZE = LABEL_MIN_PX / 0.55  # mm: a label's size at the whole-drawing view (0.55 px/mm)
_SLACK = 1e-6  # mm: float noise allowed in the clearance
_MAX_STEPS = 40  # steps out that the far spacing takes at most, on a tab
_CHUNK = 8  # segments in a run, in the search for D


def seat_stay_along(frame: Frame, side: View, tire: dict | None = None,
                    dropouts: dict | None = None, *, label_size: float = ALONG_LABEL_SIZE,
                    shown_size: float | None = None) -> View:
    """The seat stays in their common plane, beside `side`: above and behind the side view's
    seat stay line (n up and back). Given the design's values as `tire`, the rear tire's section
    in that plane is drawn (sabcad.tire.tire_section). Given them as `dropouts`, the stays end at
    their dropouts (PRD FR-19a), else at the nodes. `label_size` (mm) is the height the station
    labels are shown at, for staggering their rows (_dimensions); `shown_size`, the size the tab
    shows them at, centers the in-line labels on their lines (_dim), None for the printed size."""
    return _view(frame, side, "seat_stay_along", "seat_stay", "SeatStay", up=True,
                 extra=lambda project, point, d2, n: ([], None, [], 0.0), tire=tire,
                 dropouts=dropouts, label_size=label_size, shown_size=shown_size)


def chainstay_along(frame: Frame, side: View, *, rear_old: float, dropout_thickness: float,
                    bb_shell_od: float, bb_shell_width: float,
                    tire: dict | None = None, dropouts: dict | None = None,
                    label_size: float = ALONG_LABEL_SIZE, shown_size: float | None = None) -> View:
    """The chainstays in their common plane, below `side`'s chainstay line: with the BB shell
    (bb_shell_width along y, bb_shell_od across the stays) and the dropout plates, and, given
    the design's values as `tire`, the rear tire's section in that plane. Given them as
    `dropouts`, the stays end at their dropouts (PRD FR-19a), else at the nodes. `label_size` and
    `shown_size` are as for seat_stay_along."""
    n3 = frame.nodes

    def extra(project, point, d2, n):
        w, od = bb_shell_width / 2, bb_shell_od / 2
        bb = n3["bb"]
        a, b = point((bb[0], w, bb[2])), point((bb[0], -w, bb[2]))
        shell = _Body(a, b, od)
        corners = [(a[0] + od * d2[0], a[1] + od * d2[1]), (b[0] + od * d2[0], b[1] + od * d2[1]),
                   (b[0] - od * d2[0], b[1] - od * d2[1]), (a[0] - od * d2[0], a[1] - od * d2[1])]
        items = [Marked("OutlineChainstayAlongBbShell", [Polyline(corners, "outline", True)])]
        axle = n3["cs_dropout_l"]
        if dropouts is not None and dropouts["rear_dropout"] == CUT_TO_FIT:
            # No plate to hang O.L.D. on: an axle line with a tick at each inner face's y.
            top, bottom = (point((axle[0], s * (rear_old / 2 + AXLE_OVERHANG), axle[2]))
                           for s in (1, -1))
            items.append(Marked("CenterChainstayAlongAxle", [Polyline([top, bottom], "center")]))
            ends = [(point((axle[0] - OLD_TICK / 2 * d2[0], y, axle[2] - OLD_TICK / 2 * d2[1])),
                     point((axle[0] + OLD_TICK / 2 * d2[0], y, axle[2] + OLD_TICK / 2 * d2[1])))
                    for y in (rear_old / 2, -rear_old / 2)]
            items.append(Marked("OutlineChainstayAlongOldTicks",
                                [Line(a, b, "outline") for a, b in ends]))
            old = [(rear_old, "Old", "O.L.D. ", ends[0][0], ends[1][0])]
            return items, shell, old, OLD_TICK / 2
        half = (PLATE_LENGTH / 2, dropout_thickness / 2)
        for side_tag, sign in (("L", 1), ("R", -1)):
            c = point((axle[0], sign * plate_mid(rear_old, dropout_thickness), axle[2]))
            plate = [(c[0] + i * half[0] * d2[0] + j * half[1] * n[0],
                      c[1] + i * half[0] * d2[1] + j * half[1] * n[1])
                     for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            items.append(Marked(f"OutlineChainstayAlongDropout{side_tag}",
                                [Polyline(plate, "outline", True)]))
        old = [(rear_old, "Old", "O.L.D. ", *(point((axle[0] - PLATE_LENGTH / 2 * d2[0], y,
                                                     axle[2] - PLATE_LENGTH / 2 * d2[1]))
                                              for y in (rear_old / 2, -rear_old / 2)))]
        return items, shell, old, PLATE_LENGTH / 2

    return _view(frame, side, "chainstay_along", "chainstay", "Chainstay", up=False, extra=extra,
                 tire=tire, dropouts=dropouts, label_size=label_size, shown_size=shown_size)


def _view(frame: Frame, side: View, name: str, pair: str, tag: str, up: bool,
          extra: Callable, tire: dict | None, dropouts: dict | None, label_size: float,
          shown_size: float | None) -> View:
    """The view of the stay pair `pair` (tag `tag`): its stays, then what `extra` adds; moved
    clear of `side` along n, up and back (`up`) or down. `extra(project, point, d2, n)` gives
    (more items, the body the stays' outlines end on or None, the extra spacings behind the
    dropouts as (span, tag, label prefix, point, point), how far behind the dropout node the
    dropout spacing's extension lines start). `dropouts`, the design's values or None, ends each
    stay's outline square at its dropout's tang (the node for `plate`); a wrap-around, drawn
    whole from one dropout to the other, at both. `tire`, the design's values or None, adds the
    tire's section circle once the dimensions are placed: a reference, so no dimension moves
    for it, but a view item, so the offset keeps it ALONG_CLEAR from the side view."""
    nodes = frame.nodes
    tubes = {t.name: t for t in frame.tubes}
    left = tubes[f"{pair}_l"]
    wrap = bool(left.wrap_radius)
    a3 = nodes[left.end]  # the dropout node
    far = tube_wrap(nodes, left).corner if wrap else nodes[left.start]
    dx, dz = far[0] - a3[0], far[2] - a3[2]
    run = math.hypot(dx, dz)
    if run <= 0:
        raise ValueError(f"The {pair} has no length in the side plane.")
    dx, dz = dx / run, dz / run
    d2 = (dx, dz)
    sign = 1.0 if (dx > 0) == up else -1.0  # n up (n_z = sign * dx > 0) or down
    n = (-sign * dz, sign * dx)
    shift = (a3[0] - (a3[0] * dx + a3[2] * dz) * dx + a3[1] * n[0],
             a3[2] - (a3[0] * dx + a3[2] * dz) * dz + a3[1] * n[1])

    def project(v) -> Point:
        along = v[0] * dx + v[2] * dz
        return (along * dx - v[1] * n[0], along * dz - v[1] * n[1])

    def point(p) -> Point:
        q = project(p)
        return (q[0] + shift[0], q[1] + shift[1])

    origin = (-shift[0], -shift[1])
    added, shell, spans, foot = extra(project, point, d2, n)

    items: list = []
    for t in (left, tubes[f"{pair}_r"]):
        if t.wrap_radius and t is not left:  # one tube, drawn whole with the left
            continue
        body = _tube_body(frame, t, point(nodes[t.start]), point(nodes[t.end]),
                          project=project, origin=origin)
        suffix = "Wrap" if wrap else t.name[-1].upper()
        items.append(Marked(f"Center{tag}Along{suffix}", body.center_items()))
        stops = (None, None)
        if dropouts is not None:
            style = dropouts["rear_dropout"]
            # A wrap-around, drawn whole from its right dropout to its left, stops at both tangs.
            first = end_length(frame, f"{pair}_r", style) if wrap else None
            stops = (first, end_stop(frame, t.name, style, body))
        items.append(Marked(f"Outline{tag}Along{suffix}", _outline(body, start=shell,
                                                                    stops=stops)))
    items += added
    items += _dimensions(frame, left, tag, point, d2, n, items, spans, foot, label_size,
                         shown_size)
    if tire is not None:
        center, radius = tire_section(a3, (dx, 0.0, dz), tire)
        items.append(Marked("RefTireSection", [Circle(point(center), radius, "ref")]))
    offset = clear_offset(items, side.items, n)
    return View(name, [translate(i, offset * n[0], offset * n[1]) for i in items])


# --- the dimensions ----------------------------------------------------------------


def _unit(a: Point, b: Point) -> Point:
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def _add(p: Point, d: Point, k: float = 1.0) -> Point:
    return (p[0] + k * d[0], p[1] + k * d[1])


def _toward(direction: Point, side: Point, distance: float) -> float:
    """The `distance` of a linear_dim's line from its first point, signed to lie on the side
    of `side` (linear_dim's positive side is the left normal of the direction)."""
    left = (-direction[1], direction[0])
    return distance if left[0] * side[0] + left[1] * side[1] > 0 else -distance


def _dim(a: Point, b: Point, offset: float, label: str, finish: bool | None = None,
         shown_size: float | None = None) -> list:
    """linear_dim's dimension of a to b (its label beside the line, ALONG_LABEL_GAP clear of
    it), or with its label in line with the dimension line, beyond its first end (beyond its
    last if `finish`): for a span shorter than the label, which on screen is enlarged (FR-28)
    and would cross the extension lines. The baseline is set 0.375 x the size the label is shown
    at below the line, so the label's middle is on the line (FR-19a): `shown_size` on a tab, which
    shows the label at 9 px over its scale, growing or shrinking from its baseline; ALONG_LABEL_SIZE
    (9 px at 0.55 px/mm) when None, as page 2 and the PDF print it."""
    if finish is None:
        return linear_dim(a, b, offset, label, gap=TRUE_LABEL_GAP)
    items = linear_dim(a, b, offset, label)[:-1]
    u = _unit(a, b)
    start = _add(a, (-u[1] * offset, u[0] * offset))
    end = _add(start, u, math.dist(a, b))
    out, o = (end, u) if finish else (start, (-u[0], -u[1]))
    angle = upright(math.degrees(math.atan2(u[1], u[0])))
    t = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    up = (-t[1], t[0])
    at = _add(_add(out, o, ALONG_LABEL_GAP), up, -0.375 * (shown_size or ALONG_LABEL_SIZE))
    anchor = "start" if t[0] * o[0] + t[1] * o[1] > 0 else "end"
    return items + [Text(at, label, size=TEXT_SIZE, anchor=anchor, angle_deg=angle)]


def _outer_label_dim(a: Point, b: Point, offset: float, label: str, size: float) -> list:
    """linear_dim's dimension of a to b with its label, shown `size` tall, on the outer side of
    the line (away from what it measures), where the extension lines do not reach it: the label
    is wider than the line, so beside it on the feature side it would meet them. Its box is
    LABEL_APART_PX screen px, at the scale `size` stands for, clear of the line."""
    items = linear_dim(a, b, offset, label)
    u = _unit(a, b)
    parallel = [i for i in items if isinstance(i, Line) and math.dist(i.a, i.b) > 0
                and abs((i.b[0] - i.a[0]) * u[1] - (i.b[1] - i.a[1]) * u[0]) < 1e-6]
    line = max(parallel, key=lambda i: math.dist(i.a, i.b))
    outer = (-u[1], u[0]) if offset >= 0 else (u[1], -u[0])
    angle = upright(math.degrees(math.atan2(u[1], u[0])))
    t = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    up = (-t[1], t[0])
    mid = ((line.a[0] + line.b[0]) / 2, (line.a[1] + line.b[1]) / 2)
    clear = (EXT_CLEAR_PX + LABEL_APART_PX) * size / LABEL_MIN_PX  # mm
    if up[0] * outer[0] + up[1] * outer[1] > 0:  # the glyphs grow away from the line
        at = _add(mid, up, clear)
    else:  # they grow up toward it: the baseline is a whole label below
        at = _add(mid, up, -(size + clear))
    return items[:-1] + [Text(at, label, size=TEXT_SIZE, anchor="middle", angle_deg=angle)]


def _shown(label: Text, size: float, u: Point, normal: Point) -> tuple:
    """`label` as the screen shows it, at least `size` tall about its anchor, as its ranges along
    `u` and along `normal`. A station label runs along u, so its box is square to them."""
    corners = text_box(replace(label, size=max(label.size, size)))
    along = [c[0] * u[0] + c[1] * u[1] for c in corners]
    across = [c[0] * normal[0] + c[1] * normal[1] for c in corners]
    return min(along), max(along), min(across), max(across)


def _gap(a: tuple, b: tuple) -> float:
    """The distance between two boxes of ranges (0 if they overlap)."""
    return math.hypot(max(a[0] - b[1], b[0] - a[1], 0.0), max(a[2] - b[3], b[2] - a[3], 0.0))


def _dimensions(frame: Frame, left, tag: str, point: Callable, d2: Point, n: Point,
                geometry: list, spans: list, foot: float, label_size: float,
                shown_size: float | None) -> list:
    """The view's dimensions, drawn where the view is first built (D = 0), on the far side of
    the stays from the side view: the length and the stations stacked ALONG_STEP apart past the
    far stay's geometry, along its chord, each row out in whole ALONG_STEPs until its label, shown
    `label_size` tall, is LABEL_APART_PX screen px clear of every earlier row's (FR-28); the
    spacings square to the axis behind the dropouts
    (stacked, smallest innermost, with `spans`) and beyond the far end. The values come from
    the frame: its nodes and the bends' inputs, never from the drawing."""
    nodes = frame.nodes
    mirror = lambda p: (p[0], -p[1], p[2])  # noqa: E731
    wrap = bool(left.wrap_radius)
    a3 = nodes[left.end]
    far3 = tube_wrap(nodes, left).corner if wrap else nodes[left.start]
    a_l, a_r = point(a3), point(mirror(a3))
    f_l, f_r = point(far3), point(mirror(far3))
    chord = math.dist(a3, far3)
    bends = [(k, b) for k, b in enumerate(left.bends, 1) if b.offset != 0]
    pts = [q for seg in _segments(geometry) for q in seg]
    out: list = []

    # Rows along the far stay's chord, beyond everything drawn.
    u = _unit(a_r, f_r)
    normal = (-u[1], u[0]) if (-u[1] * n[0] + u[0] * n[1]) > 0 else (u[1], -u[0])
    edge = max((q[0] - a_r[0]) * normal[0] + (q[1] - a_r[1]) * normal[1] for q in pts)
    level = edge + ALONG_STEP
    apart = LABEL_APART_PX * label_size / LABEL_MIN_PX  # mm
    shown: list = []  # the earlier rows' labels as shown, as (along u, along the normal) ranges
    rows = [(f"Station{k}", b.pos, mm_label(b.pos)) for k, b in sorted(bends, key=lambda kb: kb[1].pos)]
    rows.append(("Length", chord, ("Chord " if bends else "") + mm_label(chord)))
    for name, span, label in rows:
        end = (a_r[0] + span * u[0], a_r[1] + span * u[1])

        def laid(at: float, end=end, label=label):
            dim = _dim(a_r, end, _toward(u, n, at), label, False, shown_size)
            return dim, _shown(dim[-1], label_size, u, normal)

        while True:  # out in whole steps until the label is clear of the earlier rows' labels
            dim, box = laid(level)
            if all(_gap(box, other) >= apart for other in shown):
                break
            level += ALONG_STEP
        if shown_size is not None:  # and, on a tab, of their lines
            lines = _lines(out)
            for k in range(_MAX_STEPS):
                trial, trial_box = laid(level + k * ALONG_STEP)
                if (all(_gap(trial_box, other) >= apart for other in shown)
                        and _clear_of(trial[-1], shown_size, lines)):
                    dim, box, level = trial, trial_box, level + k * ALONG_STEP
                    break  # none clear within the steps: it keeps its first place
        shown.append(box)
        out.append(Marked(f"Dim{tag}Along{name}", dim))
        level += ALONG_STEP

    # Spacings across the axis, behind the dropouts and beyond the far end.
    along = [q[0] * d2[0] + q[1] * d2[1] for q in pts]

    def across(a: Point, b: Point, at: float, label: str, finish: bool | None = None) -> list:
        direction = _unit(a, b)
        flow = -direction[1] * d2[0] + direction[0] * d2[1]  # the left normal's d2 component
        offset = (at - (a[0] * d2[0] + a[1] * d2[1])) / flow
        if (finish is None and label_size > ALONG_LABEL_SIZE
                and text_width(label, label_size) + 2 * LABEL_APART_PX * label_size / LABEL_MIN_PX
                > math.dist(a, b)):  # on a tab whose scale enlarges it, it no longer fits its span
            return _outer_label_dim(a, b, offset, label, label_size)
        return _dim(a, b, offset, label, finish, shown_size)

    behind = min(along) - ALONG_FIRST
    back = (-foot * d2[0], -foot * d2[1])  # the feature, behind the dropout node
    nodes_l, nodes_r = (_add(a_l, back), _add(a_r, back))
    for span, name, prefix, p, q in sorted(
            [(2 * a3[1], "SpacingDropout", "", nodes_l, nodes_r), *spans], key=lambda s: s[0]):
        out.append(Marked(f"Dim{tag}Along{name}", across(p, q, behind, prefix + mm_label(span))))
        behind -= ALONG_STEP
    far, label = max(along) + ALONG_STEP, mm_label(2 * far3[1])
    dim = across(f_l, f_r, far, label, True)
    if shown_size is not None:  # on a tab, out in steps until the label is clear of the rows' lines
        lines = _lines(out)
        for k in range(_MAX_STEPS):
            trial = across(f_l, f_r, far + k * ALONG_STEP, label, True)
            if _clear_of(trial[-1], shown_size, lines):
                dim = trial  # none clear within the steps: it keeps its first place
                break
    out.append(Marked(f"Dim{tag}AlongSpacingFar", dim))
    return out


def _lines(rows: list) -> list:
    """The segments of the dimension lines of `rows` (marked groups), their labels not among them."""
    return [(i.a, i.b) for row in rows for i in row.items if isinstance(i, Line)]


def _clear_of(label: Text, shown: float, lines: list) -> bool:
    """Whether `label`, as the tab shows it (`shown` mm tall about its anchor, centered on its
    line), is LABEL_APART_PX screen px or more from every one of `lines`."""
    box = text_box(replace(label, size=max(label.size, shown)))
    apart = LABEL_APART_PX * shown / LABEL_MIN_PX  # mm
    return all(_seg_dist(edge, line) >= apart
               for edge in zip(box, box[1:] + box[:1]) for line in lines)


# --- the offset ------------------------------------------------------------------


def _segments(items) -> list[tuple[Point, Point]]:
    """Every line the items draw, as segments; a text as its box's four edges."""
    out: list = []
    for it in items:
        match it:
            case Marked():
                out += _segments(it.items)
            case Line():
                out.append((it.a, it.b))
            case Polyline():
                pts = list(it.points) + ([it.points[0]] if it.closed else [])
                out += zip(pts, pts[1:])
            case Circle():
                pts = arc_points(it.center, it.r, 0.0, 360.0)
                out += zip(pts, pts[1:])
            case Arc():
                pts = arc_points(it.center, it.r, it.start_deg, it.end_deg)
                out += zip(pts, pts[1:])
            case Text():
                box = text_box(it)
                out += zip(box, box[1:] + box[:1])
    return out


def _point_seg(p: Point, a: Point, b: Point) -> float:
    ex, ey = b[0] - a[0], b[1] - a[1]
    k = 0.0 if ex == ey == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ex + (p[1] - a[1]) * ey)
                                               / (ex * ex + ey * ey)))
    return math.hypot(p[0] - a[0] - k * ex, p[1] - a[1] - k * ey)


def _crosses(p: Point, q: Point, a: Point, b: Point) -> bool:
    def turn(o, u, w):
        return (u[0] - o[0]) * (w[1] - o[1]) - (u[1] - o[1]) * (w[0] - o[0])

    return (turn(p, q, a) * turn(p, q, b) < 0) and (turn(a, b, p) * turn(a, b, q) < 0)


def _seg_dist(s: tuple[Point, Point], t: tuple[Point, Point]) -> float:
    if _crosses(*s, *t):
        return 0.0
    return min(_point_seg(s[0], *t), _point_seg(s[1], *t), _point_seg(t[0], *s),
               _point_seg(t[1], *s))


def _line_hi(points: list[Point]) -> float:
    """The highest v at which the hull of `points` (u, v) meets the line u = 0, -inf if none."""
    best = -math.inf
    for ui, vi in points:
        for uj, vj in points:
            if ui <= 0 <= uj:
                best = max(best, max(vi, vj) if ui == uj else vi + (vj - vi) * -ui / (uj - ui))
    return best


def _forbidden_end(s: tuple[Point, Point], t: tuple[Point, Point], clear: float) -> float:
    """The end of the interval of moves D of the segment s along v (the second coordinate) that
    bring it nearer than `clear` to t. The moves are where the line u = 0 meets the set of
    points within `clear` of the parallelogram t - s, which is convex, so the union of its
    pieces' meetings is one interval, and its end is the highest of theirs."""
    q = [[(tp[0] - sp[0], tp[1] - sp[1]) for sp in s] for tp in t]
    corners = [q[0][0], q[0][1], q[1][1], q[1][0]]
    best = _line_hi(corners)
    for (pu, pv), (qu, qv) in zip(corners, corners[1:] + corners[:1]):
        if abs(pu) <= clear:  # the disc about the corner
            best = max(best, pv + math.sqrt(clear * clear - pu * pu))
        ex, ey = qu - pu, qv - pv
        length = math.hypot(ex, ey)
        if length > 0:  # the band about the edge
            nx, ny = -ey / length * clear, ex / length * clear
            best = max(best, _line_hi([(pu + nx, pv + ny), (qu + nx, qv + ny),
                                       (qu - nx, qv - ny), (pu - nx, pv - ny)]))
    return best


def _chunks(segs: list, size: int = _CHUNK) -> list[tuple]:
    """The segments in runs of `size`, each with its box (lo_u, hi_u, lo_v, hi_v)."""
    out = []
    for i in range(0, len(segs), size):
        run = segs[i:i + size]
        us = [p[0] for seg in run for p in seg]
        vs = [p[1] for seg in run for p in seg]
        out.append(((min(us), max(us), min(vs), max(vs)), run))
    return out


def clear_offset(items, side_items, n: Point, clear: float = ALONG_CLEAR) -> float:
    """The smallest D >= 0 with `items` moved by D n at least `clear` from every item of
    `side_items` (segment to segment; texts as their boxes).

    The items move rigidly along n, so each pair of segments forbids one interval of D
    (_forbidden_end). Where D is inside a pair's interval it moves to its end, which no free
    value is skipped by; it stops when no pair is closer than `clear`. The segments are taken
    in runs, whose boxes keep most pairs from being looked at, and a run pair that D has passed
    for good is dropped."""
    u = (-n[1], n[0])  # (u, v): u across n, v along it

    def uv(seg):
        return tuple((p[0] * u[0] + p[1] * u[1], p[0] * n[0] + p[1] * n[1]) for p in seg)

    theirs = _chunks(list(map(uv, _segments(side_items))))
    pairs = []  # (their box, my box, highest D either can forbid, my segments, their segments)
    for mine_box, mine in _chunks(list(map(uv, _segments(items)))):
        for box, run in theirs:
            if box[1] + clear < mine_box[0] or box[0] - clear > mine_box[1]:
                continue
            high = box[3] + clear - mine_box[2]
            if high > 0:
                pairs.append((box, mine_box, high, mine, run))
    offset, moved = 0.0, True
    while moved:
        moved = False
        pairs = [p for p in pairs if p[2] > offset]  # D only grows
        for (t_lo_u, t_hi_u, t_lo_v, t_hi_v), (m_lo_u, m_hi_u, m_lo_v, m_hi_v), _, mine, run \
                in pairs:
            gap_u = max(t_lo_u - m_hi_u, m_lo_u - t_hi_u, 0.0)
            gap_v = max(t_lo_v - m_hi_v - offset, m_lo_v + offset - t_hi_v, 0.0)
            if gap_u * gap_u + gap_v * gap_v >= clear * clear:
                continue
            for s in mine:
                shifted = tuple((p[0], p[1] + offset) for p in s)
                for t in run:
                    if _seg_dist(shifted, t) < clear - _SLACK:
                        end = offset + _forbidden_end(shifted, t, clear)
                        if end > offset:
                            offset, moved = end, True
                            shifted = tuple((p[0], p[1] + offset) for p in s)
    return offset
