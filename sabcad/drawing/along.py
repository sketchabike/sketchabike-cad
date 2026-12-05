# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The stays drawn along themselves (PRD FR-19a): a stay pair's view square onto its own plane,
so the stays' lengths and spacings are true, drawn beside the side view.

A pair mirrors itself across the centre plane, so its two chords are coplanar. The plane holds
the pair's side-view stay line and the y axis. With A the dropout node and d = (dx, 0, dz) the
unit side-view direction of the line to the pair's far node, a model point P is drawn at

    A_side + ((P - A) . d) d2 + (D + (Y0 - P_y)) n

where d2 = (dx, dz) is the side-view direction, n the unit normal to it on the view's side, Y0
the left dropout node's y, and D the offset that keeps the whole view ALONG_CLEAR from the side
view. The rider's left stay (+y) is the nearer to the side view. The map is linear (plus the
fixed shift), so bent, tapered and wrap-around stays are drawn by the machinery of the side view
and the plan (sabcad.drawing.side), through it.
"""

import math
from collections import defaultdict
from typing import Callable

from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Point, Polyline, Text, View,
                                       arc_points, text_box, translate)
from sabcad.drawing.side import _Body, _outline, _tube_body
from sabcad.dropouts import PLATE_LENGTH, plate_mid
from sabcad.model import Frame
from sabcad.wrap import tube_wrap

ALONG_CLEAR = 30.0  # mm: every item of an along view this far from every item of the side view
_SLACK = 1e-6  # mm: float noise allowed in the clearance
_CELL = 60.0  # mm: the search's grid


def seat_stay_along(frame: Frame, side: View) -> View:
    """The seat stays in their common plane, beside `side`: above and behind the side view's
    seat stay line (n up and back)."""
    return _view(frame, side, "seat_stay_along", "seat_stay", "SeatStay", up=True,
                 extra=lambda project, point, d2, n: ([], None))


def chainstay_along(frame: Frame, side: View, *, rear_old: float, dropout_thickness: float,
                    bb_shell_od: float, bb_shell_width: float) -> View:
    """The chainstays in their common plane, below `side`'s chainstay line: with the BB shell
    (bb_shell_width along y, bb_shell_od across the stays) and the dropout plates."""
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
        half = (PLATE_LENGTH / 2, dropout_thickness / 2)
        for side_tag, sign in (("L", 1), ("R", -1)):
            c = point((axle[0], sign * plate_mid(rear_old, dropout_thickness), axle[2]))
            plate = [(c[0] + i * half[0] * d2[0] + j * half[1] * n[0],
                      c[1] + i * half[0] * d2[1] + j * half[1] * n[1])
                     for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            items.append(Marked(f"OutlineChainstayAlongDropout{side_tag}",
                                [Polyline(plate, "outline", True)]))
        return items, shell

    return _view(frame, side, "chainstay_along", "chainstay", "Chainstay", up=False, extra=extra)


def _view(frame: Frame, side: View, name: str, pair: str, tag: str, up: bool,
          extra: Callable) -> View:
    """The view of the stay pair `pair` (tag `tag`): its stays, then what `extra` adds; moved
    clear of `side` along n, up and back (`up`) or down. `extra(project, point, d2, n)` gives
    (more items, the body the stays' outlines end on or None)."""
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
    added, shell = extra(project, point, d2, n)

    items: list = []
    for t in (left, tubes[f"{pair}_r"]):
        if t.wrap_radius and t is not left:  # one tube, drawn whole with the left
            continue
        body = _tube_body(frame, t, point(nodes[t.start]), point(nodes[t.end]),
                          project=project, origin=origin)
        suffix = "Wrap" if wrap else t.name[-1].upper()
        items.append(Marked(f"Centre{tag}Along{suffix}", body.centre_items()))
        items.append(Marked(f"Outline{tag}Along{suffix}", _outline(body, start=shell)))
    items += added
    offset = clear_offset(items, side.items, n)
    return View(name, [translate(i, offset * n[0], offset * n[1]) for i in items])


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
                pts = arc_points(it.centre, it.r, 0.0, 360.0)
                out += zip(pts, pts[1:])
            case Arc():
                pts = arc_points(it.centre, it.r, it.start_deg, it.end_deg)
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
    """The largest v at which the hull of `points` (u, v) meets the line u = 0, -inf if none."""
    best = -math.inf
    for ui, vi in points:
        for uj, vj in points:
            if ui <= 0 <= uj:
                best = max(best, max(vi, vj) if ui == uj else vi + (vj - vi) * -ui / (uj - ui))
    return best


def _clear_from(s: tuple[Point, Point], t: tuple[Point, Point], clear: float) -> float:
    """How far to move the segment s along v (the second coordinate) to be `clear` away from t
    for good: the end of the interval of moves that bring them closer than `clear`. That
    interval is where the line u = 0 meets the set of points within `clear` of the
    parallelogram t - s, a convex set, so the union of the hulls of its pieces' meetings."""
    q = [[(tp[0] - sp[0], tp[1] - sp[1]) for sp in s] for tp in t]
    corners = [q[0][0], q[0][1], q[1][1], q[1][0]]
    best = _line_hi(corners)
    for (pu, pv), (qu, qv) in zip(corners, corners[1:] + corners[:1]):
        if abs(pu) <= clear:
            best = max(best, pv + math.sqrt(clear * clear - pu * pu))
        ex, ey = qu - pu, qv - pv
        length = math.hypot(ex, ey)
        if length > 0:
            nx, ny = -ey / length * clear, ex / length * clear
            best = max(best, _line_hi([(pu + nx, pv + ny), (qu + nx, qv + ny),
                                       (qu - nx, qv - ny), (pu - nx, pv - ny)]))
    return best


def clear_offset(items, side_items, n: Point, clear: float = ALONG_CLEAR) -> float:
    """The smallest D >= 0 with `items` moved by D n at least `clear` from every item of
    `side_items` (segment to segment; texts as their boxes). The items' lines are at D = 0 where
    given. The search moves D up to the end of the interval a too-close pair forbids, then
    looks again, so it only works on the pairs that are in the way."""
    u = (-n[1], n[0])  # (u, v): u across n, v along it

    def uv(seg):
        return tuple((p[0] * u[0] + p[1] * u[1], p[0] * n[0] + p[1] * n[1]) for p in seg)

    grid: dict[tuple[int, int], list] = defaultdict(list)
    for seg in map(uv, _segments(side_items)):
        lo_u, hi_u = sorted((seg[0][0], seg[1][0]))
        lo_v, hi_v = sorted((seg[0][1], seg[1][1]))
        boxed = (seg, lo_u, lo_v, hi_u, hi_v)
        for i in range(int(lo_u // _CELL), int(hi_u // _CELL) + 1):
            for j in range(int(lo_v // _CELL), int(hi_v // _CELL) + 1):
                grid[i, j].append(boxed)
    mine = list(map(uv, _segments(items)))
    offset = 0.0
    while True:
        moved = offset
        for s in mine:
            lo_u, hi_u = sorted((s[0][0], s[1][0]))
            lo_v, hi_v = sorted((s[0][1] + offset, s[1][1] + offset))
            lo_u, hi_u, lo_v, hi_v = lo_u - clear, hi_u + clear, lo_v - clear, hi_v + clear
            shifted = tuple((p[0], p[1] + offset) for p in s)
            seen: set = set()
            for i in range(int(lo_u // _CELL), int(hi_u // _CELL) + 1):
                for j in range(int(lo_v // _CELL), int(hi_v // _CELL) + 1):
                    for boxed in grid.get((i, j), ()):
                        t, t_lo_u, t_lo_v, t_hi_u, t_hi_v = boxed
                        if (t_hi_u < lo_u or t_lo_u > hi_u or t_hi_v < lo_v or t_lo_v > hi_v
                                or id(t) in seen):
                            continue
                        seen.add(id(t))
                        if _seg_dist(shifted, t) < clear - _SLACK:
                            moved = max(moved, offset + _clear_from(shifted, t, clear))
        if moved <= offset:
            return offset
        offset = moved
