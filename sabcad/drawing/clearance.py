# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The Side tab's dimension labels, placed for the scale the tab is shown at (PRD FR-28).

The web page shows every label at least LABEL_MIN_PX tall, enlarged about its anchor, so a label
that is clear of every line on paper can meet lines on screen. `clear_labels` re-places each side
view dimension's label for a scale in px/mm: first LABEL_CLEAR_PX from its own dimension line or
arc, then, where another line crosses it or comes nearer than that, slid along its own line to the
nearest clear place, or else set just past an end of the line, outside (the nearest clear place,
the end away from the frame's center first on a tie), with the line extended under it. A label that is clear stays where the printed page puts it (after the own-line move).
The printed pages never call this: it is for the screen only."""

import math
from dataclasses import replace

from sabcad.drawing.along import LABEL_MIN_PX
from sabcad.drawing.dims import LABEL_GAP
from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Point, Polyline, Text,
                                       arc_points, item_points, text_box, text_width)

LABEL_CLEAR_PX = 2.0  # every label is this far, on screen, from every line (FR-28)
_EPS_PX = 1e-6  # kept beyond it, so a scale changing by 1e-9 does not undo a placement
STEP_PX = 0.5  # the search along a line goes in steps of this many screen px
OUTSIDE_PX = 120.0  # the farthest an outside label's near edge goes beyond the line's end
# The twelve dimensions of the side view (FR-18); the along views' groups are not among them.
LENGTH_TAGS = ("DimTopTube", "DimSeatTube", "DimHeadTube", "DimFork", "DimRake", "DimChainstay",
               "DimBbDrop", "DimStack", "DimReach", "DimWheelbase")
ANGLE_TAGS = ("DimSeatAngle", "DimHeadAngle")
TIRE_ARCS = "RefTire"  # the tire's arcs (side.tire_arcs), broken behind labels afterwards
_DESCENDERS = set("gjpqy,;()[]{}|_@")

Segment = tuple[Point, Point]


def _shown_size(t: Text, scale: float) -> float:
    return max(t.size, LABEL_MIN_PX / scale)


def _full_box(t: Text, scale: float) -> list[Point]:
    return text_box(replace(t, size=_shown_size(t, scale)))


def shown_box(t: Text, scale: float) -> list[Point]:
    """The box the screen shows for `t` at `scale` px/mm: its size raised to LABEL_MIN_PX / scale
    about its anchor (x and baseline fixed), as text_box gives it, less the descender band when
    the text has no descender character: its ink then runs from the baseline up."""
    box = _full_box(t, scale)
    if set(t.text) & _DESCENDERS:
        return box
    lift = ((box[3][0] - box[0][0]) * 0.2, (box[3][1] - box[0][1]) * 0.2)
    return [(box[0][0] + lift[0], box[0][1] + lift[1]), (box[1][0] + lift[0], box[1][1] + lift[1]),
            *box[2:]]


# --- geometry ------------------------------------------------------------------------


def segments(items) -> list[Segment]:
    """Every straight piece of the drawing items (curves as their polylines), texts excluded."""
    out: list[Segment] = []
    for it in items:
        if isinstance(it, Marked):
            out += segments(it.items)
        elif isinstance(it, Line):
            out.append((it.a, it.b))
        elif isinstance(it, Polyline):
            pts = list(it.points) + ([it.points[0]] if it.closed else [])
            out += list(zip(pts, pts[1:]))
        elif isinstance(it, (Arc, Circle)):
            pts = (arc_points(it.center, it.r, it.start_deg, it.end_deg) if isinstance(it, Arc)
                   else arc_points(it.center, it.r, 0, 360))
            out += list(zip(pts, pts[1:]))
    return out


def _texts(items) -> list[Text]:
    out: list[Text] = []
    for it in items:
        if isinstance(it, Marked):
            out += _texts(it.items)
        elif isinstance(it, Text):
            out.append(it)
    return out


def _point_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    s = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)
    s = min(1.0, max(0.0, s))
    return math.hypot(p[0] - a[0] - s * dx, p[1] - a[1] - s * dy)


def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _crosses(p: Point, q: Point, r: Point, s: Point) -> bool:
    d1, d2, d3, d4 = _cross(p, q, r), _cross(p, q, s), _cross(r, s, p), _cross(r, s, q)
    return d1 * d2 <= 0 and d3 * d4 <= 0 and not (d1 == d2 == 0 and d3 == d4 == 0)


def _inside(box: list[Point], p: Point) -> bool:
    signs = [_cross(a, b, p) for a, b in zip(box, box[1:] + box[:1])]
    return all(s >= 0 for s in signs) or all(s <= 0 for s in signs)


def box_segment_gap(box: list[Point], seg: Segment) -> float:
    """The least distance from the convex `box` to the segment (0 where they touch)."""
    a, b = seg
    edges = list(zip(box, box[1:] + box[:1]))
    if _inside(box, a) or _inside(box, b) or any(_crosses(a, b, e, f) for e, f in edges):
        return 0.0
    return min([_point_segment(p, a, b) for p in box]
               + [_point_segment(p, e, f) for p in seg for e, f in edges])


def _apart(p: list[Point], q: list[Point]) -> bool:
    """Whether the convex polygons p and q do not overlap (touching is not overlap)."""
    for poly in (p, q):
        for a, b in zip(poly, poly[1:] + poly[:1]):
            nx, ny = b[1] - a[1], a[0] - b[0]
            on_p = [nx * x + ny * y for x, y in p]
            on_q = [nx * x + ny * y for x, y in q]
            if max(on_p) <= min(on_q) + 1e-12 or max(on_q) <= min(on_p) + 1e-12:
                return True
    return False


def _bounds(points) -> tuple[float, float, float, float]:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


# --- one label -----------------------------------------------------------------------


class _Grid:
    """The segments of the groups (`owned`: a list of segments for each), in square cells of side
    `cell`, so that only those near a box are looked at."""

    def __init__(self, owned: list[list[Segment]], cell: float):
        self.cell = cell
        self.cells: dict[tuple[int, int], list[tuple[int, Segment]]] = {}
        for owner, segs in enumerate(owned):
            for seg in segs:
                (ax, ay), (bx, by) = seg
                for i in range(*self.span(min(ax, bx), max(ax, bx))):
                    for j in range(*self.span(min(ay, by), max(ay, by))):
                        self.cells.setdefault((i, j), []).append((owner, seg))

    def span(self, lo: float, hi: float) -> tuple[int, int]:
        return math.floor(lo / self.cell), math.floor(hi / self.cell) + 1

    def near(self, x0: float, y0: float, x1: float, y1: float, skip: int):
        """The segments of every group but `skip` whose bounding box meets the rectangle."""
        seen: set[int] = set()
        for i in range(*self.span(x0, x1)):
            for j in range(*self.span(y0, y1)):
                for owner, seg in self.cells.get((i, j), ()):
                    if owner == skip or id(seg) in seen:
                        continue
                    seen.add(id(seg))
                    (ax, ay), (bx, by) = seg
                    if not (max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0
                            or min(ay, by) > y1):
                        yield seg


class _Field:
    """What a label must keep clear of at `scale` px/mm: its own group's lines, the other groups'
    lines (looked up in `grid`), and the other labels' boxes."""

    def __init__(self, scale: float, own: list[Segment], grid: _Grid, skip: int,
                 boxes: list[list[Point]], inked: list[list[Point]]):
        self.scale, self.need = scale, (LABEL_CLEAR_PX + _EPS_PX) / scale
        self.tol = 1e-9  # mm: float noise in a gap met to the last digit
        self.own, self.grid, self.skip, self.boxes, self.inked = own, grid, skip, boxes, inked

    def line_clear(self, seg: Segment) -> bool:
        """Whether `seg`, a line the label's group would gain, is 2 px from every other label."""
        return all(box_segment_gap(box, seg) >= self.need - self.tol for box in self.inked)

    def own_gap(self, t: Text) -> float:
        box = shown_box(t, self.scale)
        x0, y0, x1, y1 = _bounds(box)
        best = math.inf
        for a, b in self.own:  # a segment farther by its bounding box than `best` cannot win
            if (min(a[0], b[0]) - x1 >= best or x0 - max(a[0], b[0]) >= best
                    or min(a[1], b[1]) - y1 >= best or y0 - max(a[1], b[1]) >= best):
                continue
            best = min(best, box_segment_gap(box, (a, b)))
        return best

    def clear(self, t: Text) -> bool:
        """Whether `t` is 2 px from every line, its own group's included, and overlaps no label."""
        box = shown_box(t, self.scale)
        x0, y0, x1, y1 = _bounds(box)
        r = self.need
        if any(box_segment_gap(box, s) < r - self.tol for s in self.own):
            return False
        if any(box_segment_gap(box, seg) < r - self.tol
               for seg in self.grid.near(x0 - r, y0 - r, x1 + r, y1 + r, self.skip)):
            return False
        full = _full_box(t, self.scale)
        return all(_apart(full, other) for other in self.boxes)

    def moved_away(self, t: Text, away: Point) -> Text:
        """`t` moved along the unit `away` just far enough that its box is 2 px from its own
        lines (never toward them: a label that is far enough stays)."""
        if self.own_gap(t) >= self.need - self.tol:
            return t

        def at(s: float) -> Text:
            return _shift(t, away, s)

        hi = self.need - self.own_gap(t)
        for _ in range(40):  # the move that is far enough, by doubling
            if self.own_gap(at(hi)) >= self.need - self.tol:
                break
            hi *= 2
        lo = 0.0
        for _ in range(30):  # the least such move, by halving
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if self.own_gap(at(mid)) >= self.need - self.tol else (mid, hi)
        return at(hi)


def _shift(t: Text, d: Point, s: float) -> Text:
    return replace(t, at=(t.at[0] + d[0] * s, t.at[1] + d[1] * s))


def _length_group(group: Marked, field: _Field, center: Point) -> Marked:
    """A length dimension's group with its label placed: 2 px off its own lines, then, if not
    clear, slid to the nearest clear place along the line (the end away from `center` first on a
    tie), then, if there is none, set past an end of the line, which is drawn on under it."""
    label = next(i for i in group.items if isinstance(i, Text))
    a = math.radians(label.angle_deg)
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    lines = [i for i in group.items if isinstance(i, Line) and math.dist(i.a, i.b) > 0
             and abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9]
    if not lines:
        return group
    main = max(lines, key=lambda i: math.dist(i.a, i.b))
    mid = ((main.a[0] + main.b[0]) / 2, (main.a[1] + main.b[1]) / 2)

    def along(p: Point) -> float:  # position on the line, from its middle
        return (p[0] - mid[0]) * u[0] + (p[1] - mid[1]) * u[1]

    side = (label.at[0] - mid[0]) * n[0] + (label.at[1] - mid[1]) * n[1]
    placed = field.moved_away(label, n if side >= 0 else (-n[0], -n[1]))
    if field.clear(placed):
        return _with(group, label, placed)

    scale, step = field.scale, STEP_PX / field.scale
    width = text_width(label.text, _shown_size(label, scale))
    lo, hi = sorted((along(main.a), along(main.b)))
    ends = sorted((main.a, main.b), key=lambda p: -math.dist(p, center))  # farthest first
    first = 1.0 if along(ends[0]) > 0 else -1.0
    here = along(placed.at)
    for j in range(int(max(0.0, hi - lo - width) / 2 / step) + 1):
        for sign in ((first, -first) if j else (first,)):
            s = sign * j * step
            if lo + width / 2 <= here + s <= hi - width / 2:
                moved = _shift(placed, u, s)
                if field.clear(moved):
                    return _with(group, label, moved)
    for j in range(int(OUTSIDE_PX / STEP_PX) + 1):  # the nearest clear place, either end
        d = LABEL_GAP + j * step  # the label's near edge, beyond the end
        for end in ends:
            sign = 1.0 if along(end) > 0 else -1.0
            moved = _shift(placed, u, along(end) + sign * (d + width / 2) - here)
            tip = _shift(replace(label, at=end), u, sign * (d + width)).at
            if field.clear(moved) and field.line_clear((end, tip)):
                longer = Line(tip, main.b, main.style) if end == main.a \
                    else Line(main.a, tip, main.style)
                return _with(group, label, moved, main, longer)
    return _with(group, label, placed)


def _angle_group(group: Marked, field: _Field) -> Marked:
    """An angle dimension's group with its label 2 px off its own lines and arc, moved on out
    along its mid angle to the nearest place clear of the others if it is not."""
    label = next(i for i in group.items if isinstance(i, Text))
    arc = next(i for i in group.items if isinstance(i, Arc))
    mid = math.radians((arc.start_deg + arc.end_deg) / 2)
    away = (math.cos(mid), math.sin(mid))
    placed = field.moved_away(label, away)
    for j in range(int(OUTSIDE_PX / STEP_PX) + 1):
        moved = _shift(placed, away, j * STEP_PX / field.scale)
        if field.clear(moved):
            return _with(group, label, moved)
    return _with(group, label, placed)


def _with(group: Marked, label: Text, new: Text, line: Line | None = None,
          longer: Line | None = None) -> Marked:
    """`group` with its label `label` made `new` (and its line `line` made `longer`); the group
    itself if nothing changes."""
    items = [new if i is label else longer if (line is not None and i is line) else i
             for i in group.items]
    return group if items == list(group.items) else replace(group, items=items)


def clear_labels(items: list, scale: float) -> list:
    """`items` (a side view's items and whatever else the tab draws) with the label of every side
    view dimension group (LENGTH_TAGS, ANGLE_TAGS) placed for `scale` px/mm, in the order the
    groups stand in `items`. Every other item is returned as it is, the same object."""
    top = list(items)
    # The tire's arcs are broken behind every label, as the screen shows it (FR-18a), so they are
    # no obstacle: the whole arcs are in `items` only for the tab's box.
    seg = [[] if getattr(i, "tag", None) == TIRE_ARCS else segments([i]) for i in top]
    txt = [_texts([i]) for i in top]
    x0, y0, x1, y1 = _bounds([p for i in top for p in item_points(i)])
    center = ((x0 + x1) / 2, (y0 + y1) / 2)
    grid = _Grid(seg, 5 * LABEL_GAP * max(1.0, LABEL_MIN_PX / scale / LABEL_GAP))
    dims = [isinstance(i, Marked) and i.tag in LENGTH_TAGS + ANGLE_TAGS for i in top]
    for i, item in enumerate(top):
        if not dims[i]:
            continue
        # a label to be placed later keeps clear of this one when its turn comes
        placed = [t for j, ts in enumerate(txt) if j != i and (j < i or not dims[j]) for t in ts]
        field = _Field(scale, seg[i], grid, i, [_full_box(t, scale) for t in placed],
                       [shown_box(t, scale) for t in placed])
        new = (_angle_group(item, field) if item.tag in ANGLE_TAGS
               else _length_group(item, field, center))
        if new is not item:
            top[i], seg[i], txt[i] = new, segments([new]), _texts([new])
            grid = _Grid(seg, grid.cell)
    return top
