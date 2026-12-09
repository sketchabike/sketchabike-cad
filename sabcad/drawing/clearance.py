# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The Side tab's dimension labels, placed for the scale the tab is shown at (PRD FR-28).

The web page shows every label at least LABEL_MIN_PX tall, enlarged about its anchor, so a label
that is clear of every line on paper can meet lines on screen. `clear_labels` re-places each side
view dimension's label for a scale in px/mm. A label is clear when its shown box is LABEL_CLEAR_PX
from every line, its own dimension's included, and one label height (its shown size) from every other label. The
label is first moved away from its own line or arc to that distance; if it is then not clear it
slides along its own line to the nearest clear place; else it is set just past an end of the line
(the end away from the frame's center first), the line drawn on under it (an end is used only if
that line is LABEL_CLEAR_PX from every other group's line and crosses none); else the whole dimension
steps away from the frame, STEP_PX at a time, and the same places are tried again. The printed
pages never call this: it is for the screen only."""

import math
from dataclasses import replace
from functools import lru_cache

from sabcad.drawing.along import LABEL_MIN_PX
from sabcad.drawing.dims import LABEL_GAP, TICK, annotation_scale
from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Point, Polyline, Text,
                                       arc_points, item_points, text_box, text_width)

LABEL_CLEAR_PX = 2.0  # every label is this far, on screen, from every line (FR-28)
_EPS_PX = 1e-6  # kept beyond it, so a scale change of 1e-9 does not undo a placement
STEP_PX = 0.5  # the search along a line goes in steps of this many screen px
STEP_OUT_PX = 2.0  # a dimension steps away from the frame by this many screen px at a time
MAX_STEPS = 40  # and at most this many times
OUTSIDE_PX = 120.0  # an angle label goes outward at most this far
TIRE_ARCS = "RefTire"  # the tire's arcs (side.tire_arcs), broken behind labels afterwards
# The twelve dimensions of the side view (FR-18); the along views' groups are not among them.
LENGTH_TAGS = ("DimTopTube", "DimSeatTube", "DimHeadTube", "DimFork", "DimRake", "DimChainstay",
               "DimBbDrop", "DimStack", "DimReach", "DimWheelbase")
ANGLE_TAGS = ("DimSeatAngle", "DimHeadAngle")
_DESCENDERS = set("gjpqy,;()[]{}|_@")
_CELL = 40.0  # mm: the side of a cell of the grid the lines are looked up in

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


def label_height(t: Text, scale: float) -> float:
    """The size the screen shows `t` at: the least gap between it and another label."""
    return _shown_size(t, scale)


# --- geometry ------------------------------------------------------------------------

_SEGMENTS: dict[int, tuple[object, list]] = {}  # id -> (the item, its segments and texts)


def _pieces(item) -> tuple[list, list]:
    """(the segments, the texts) of one drawing item, kept for as long as the item is the same
    object (the tab is laid again and again from the same items)."""
    hit = _SEGMENTS.get(id(item))
    if hit is not None and hit[0] is item:
        return hit[1]
    pieces = (segments([item]), _texts([item]))
    if len(_SEGMENTS) > 512:
        _SEGMENTS.clear()
    _SEGMENTS[id(item)] = (item, pieces)
    return pieces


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


def box_gap(p: list[Point], q: list[Point]) -> float:
    """The least distance between the convex boxes `p` and `q` (0 where they touch)."""
    if not _apart(p, q):
        return 0.0
    return min(box_segment_gap(p, edge) for edge in zip(q, q[1:] + q[:1]))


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


def _seg_bounds(seg: Segment) -> tuple[float, float, float, float]:
    (ax, ay), (bx, by) = seg
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


def _bounds(points) -> tuple[float, float, float, float]:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


# --- what a label keeps clear of -----------------------------------------------------


_CELLS: dict[int, tuple[list, list]] = {}  # id -> (a segment list, its cells)


class _Grid:
    """The segments of the groups, each group's under its own number, in square cells, so that
    only those near a box are looked at. A group's segments are replaced as a whole."""

    PAD = 1e-6  # mm: a segment is put in a cell it only just misses

    def __init__(self, cell: float):
        self.cell = cell
        self.cells: dict[tuple[int, int], list[tuple[int, int, Segment]]] = {}
        self.version: dict[int, int] = {}

    def span(self, lo: float, hi: float) -> tuple[int, int]:
        return math.floor(lo / self.cell), math.floor(hi / self.cell) + 1

    def put(self, key: int, segs: list[Segment]) -> None:
        version = self.version[key] = self.version.get(key, 0) + 1
        for cell, seg in self.cells_of(segs):
            self.cells.setdefault(cell, []).append((key, version, seg))

    def cells_of(self, segs: list[Segment]) -> list[tuple[tuple[int, int], Segment]]:
        """(cell, segment) for every cell a segment of `segs` runs through, kept for as long as
        `segs` is the same list (the tab is laid again and again from the same items)."""
        hit = _CELLS.get(id(segs))
        if hit is not None and hit[0] is segs:
            return hit[1]
        out = []
        for seg in segs:
            (ax, ay), (bx, by) = seg
            for i in range(*self.span(min(ax, bx), max(ax, bx))):
                # only the cells the segment runs through: its y range over this column
                x0, x1 = max(min(ax, bx), i * self.cell), min(max(ax, bx), (i + 1) * self.cell)
                if ax == bx:
                    lo, hi = min(ay, by), max(ay, by)
                else:
                    y0, y1 = (ay + (by - ay) * (x - ax) / (bx - ax) for x in (x0, x1))
                    lo, hi = min(y0, y1) - self.PAD, max(y0, y1) + self.PAD
                out += [((i, j), seg) for j in range(*self.span(lo, hi))]
        if len(_CELLS) > 512:
            _CELLS.clear()
        _CELLS[id(segs)] = (segs, out)
        return out

    def near(self, x0: float, y0: float, x1: float, y1: float, skip: int):
        """The segments of every group but `skip` whose bounding box meets the rectangle."""
        seen: set[int] = set()
        for i in range(*self.span(x0, x1)):
            for j in range(*self.span(y0, y1)):
                for key, version, seg in self.cells.get((i, j), ()):
                    if key == skip or version != self.version[key] or id(seg) in seen:
                        continue
                    seen.add(id(seg))
                    (ax, ay), (bx, by) = seg
                    if not (max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0
                            or min(ay, by) > y1):
                        yield seg


class _Others:
    """The labels already placed or not to move, as shown at a scale: their boxes. `boxes` keeps
    each label's boxes (its full box, its ink box and the ink box's bounds) by the label's id,
    for the labels of one `clear_labels` (one scale), which are the same for every group."""

    def __init__(self, texts: list[Text], scale: float, boxes: dict[int, tuple]):
        for t in texts:
            if id(t) not in boxes:
                ink = shown_box(t, scale)
                boxes[id(t)] = (t, _full_box(t, scale), ink, _bounds(ink))
        got = [boxes[id(t)] for t in texts]
        self.full = [b[1] for b in got]
        self.ink = [b[2] for b in got]
        self.ink_bounds = [b[3] for b in got]


class _Field:
    """What a label of group `skip` must keep clear of at `scale` px/mm: its own group's lines
    `own`, the other groups' lines (in `grid`), and the other labels (`others`)."""

    def __init__(self, scale: float, own: list[Segment], grid: _Grid, skip: int, others: _Others):
        self.scale, self.need = scale, (LABEL_CLEAR_PX + _EPS_PX) / scale
        self.tol = 1e-9  # mm: float noise in a gap met to the last digit
        self.own, self.grid, self.skip, self.others = own, grid, skip, others
        self.own_bounds = [_seg_bounds(seg) for seg in own]

    def line_clear(self, seg: Segment) -> bool:
        """Whether `seg`, a line the label's group would gain, is 2 px from every other label."""
        least = self.need - self.tol
        sx0, sy0, sx1, sy1 = _seg_bounds(seg)
        return all(box_segment_gap(box, seg) >= least
                   for box, (x0, y0, x1, y1) in zip(self.others.ink, self.others.ink_bounds)
                   if not (sx0 - x1 >= least or x0 - sx1 >= least or sy0 - y1 >= least
                           or y0 - sy1 >= least))  # a box and a segment whose bounds are
        # `least` apart in x or y are at least that far apart

    def apart_from_lines(self, seg: Segment) -> bool:
        """Whether `seg`, a line the label's group would gain, is 2 px from every line of every
        other group and crosses none."""
        (ax, ay), (bx, by) = seg
        r = self.need
        least = r - self.tol
        for s in self.grid.near(min(ax, bx) - r, min(ay, by) - r, max(ax, bx) + r,
                                max(ay, by) + r, self.skip):
            if _crosses(seg[0], seg[1], s[0], s[1]):
                return False
            if min(_point_segment(seg[0], *s), _point_segment(seg[1], *s),
                   _point_segment(s[0], *seg), _point_segment(s[1], *seg)) < least:
                return False
        return True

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

    def stopper(self, t: Text) -> Segment | None:
        """A line (its own group's or another's) that `t` is less than 2 px from, or None."""
        box = shown_box(t, self.scale)
        x0, y0, x1, y1 = _bounds(box)
        r = self.need
        least = r - self.tol
        for s, (sx0, sy0, sx1, sy1) in zip(self.own, self.own_bounds):
            if (sx0 - x1 >= least or x0 - sx1 >= least or sy0 - y1 >= least
                    or y0 - sy1 >= least):
                continue  # the segment's bounds are `least` from the box's: so is the segment
            if box_segment_gap(box, s) < least:
                return s
        for seg in self.grid.near(x0 - r, y0 - r, x1 + r, y1 + r, self.skip):
            if box_segment_gap(box, seg) < least:
                return seg
        return None

    def stopped_by(self, t: Text, seg: Segment) -> bool:
        """Whether `t` is less than 2 px from the line `seg`."""
        return box_segment_gap(shown_box(t, self.scale), seg) < self.need - self.tol

    def labels_clear(self, t: Text) -> bool:
        """Whether `t` overlaps no label and is a label height (its shown size) from each."""
        box = shown_box(t, self.scale)
        x0, y0, x1, y1 = _bounds(box)
        full, space = _full_box(t, self.scale), label_height(t, self.scale)
        for other_full, other, (ox0, oy0, ox1, oy1) in zip(
                self.others.full, self.others.ink, self.others.ink_bounds):
            if (ox0 > x1 + space or ox1 < x0 - space or oy0 > y1 + space or oy1 < y0 - space):
                continue
            if not _apart(full, other_full) or box_gap(box, other) < space:
                return False
        return True

    def clear(self, t: Text) -> bool:
        """Whether `t` is 2 px from every line, its own group's included, overlaps no label and
        is a label height (its shown size) from each."""
        return self.stopper(t) is None and self.labels_clear(t)

    def moved_away(self, t: Text, away: Point) -> Text:
        """`t` moved along the unit `away` just far enough that its box is 2 px from its own
        lines (never toward them: a label that is far enough stays)."""
        for _ in range(8):  # moving by the deficit is nearly enough for a line
            deficit = self.need - self.own_gap(t)
            if deficit <= self.tol:
                return t
            t = _shift(t, away, deficit)
        base = t  # a curve gains less than it is moved by: bracket, then bisect
        hi = max(self.need - self.own_gap(t), 1e-6)
        for _ in range(40):
            if self.own_gap(_shift(base, away, hi)) >= self.need - self.tol:
                break
            hi *= 2
        lo = 0.0
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if self.own_gap(_shift(base, away, mid)) >= self.need - self.tol \
                else (mid, hi)
        return _shift(base, away, hi)


def _shift(t: Text, d: Point, s: float) -> Text:
    return replace(t, at=(t.at[0] + d[0] * s, t.at[1] + d[1] * s))


# --- one dimension -------------------------------------------------------------------


def _stepped(group: Marked, u: Point, nout: Point, s: float) -> Marked:
    """`group` with its dimension line, ticks and label `s` mm further out along the unit `nout`
    (the side its extension lines go to), its extension lines lengthened to meet the line."""
    def out(p: Point) -> Point:
        return (p[0] + nout[0] * s, p[1] + nout[1] * s)

    items = []
    for it in group.items:
        if isinstance(it, Text):
            items.append(_shift(it, nout, s))
        elif isinstance(it, Line):
            d = (it.b[0] - it.a[0], it.b[1] - it.a[1])
            if abs(d[0] * u[0] + d[1] * u[1]) <= 1e-9 * (math.hypot(*d) + 1e-12) and \
                    math.hypot(*d) > 0:  # an extension line: its far end moves
                far_b = d[0] * nout[0] + d[1] * nout[1] > 0
                items.append(replace(it, b=out(it.b)) if far_b else replace(it, a=out(it.a)))
            else:
                items.append(replace(it, a=out(it.a), b=out(it.b)))
        else:
            items.append(it)
    return replace(group, items=items)


def _length_group(group: Marked, scale: float, field_for, center: Point) -> Marked:
    """A length dimension's group with its label placed: 2 px off its own lines, then, if not
    clear, slid to the nearest clear place along the line, else set just past an end of the line,
    the line drawn on under it (an end is used only if that line is 2 px from every other group's
    line and crosses none); else the whole dimension steps out and the same is tried again."""
    label = next(i for i in group.items if isinstance(i, Text))
    a = math.radians(label.angle_deg)
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    lines = [i for i in group.items if isinstance(i, Line) and math.dist(i.a, i.b) > 0]
    along_lines = [i for i in lines if abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1])
                   < 1e-9]
    if not along_lines:
        return group
    main0 = max(along_lines, key=lambda i: math.dist(i.a, i.b))
    mid0 = ((main0.a[0] + main0.b[0]) / 2, (main0.a[1] + main0.b[1]) / 2)
    ext = [i for i in lines if abs((i.b[0] - i.a[0]) * u[0] + (i.b[1] - i.a[1]) * u[1]) < 1e-9]
    if ext:  # the side the extension lines go to is the outer one
        e = ext[0]
        sign = 1.0 if (e.b[0] - e.a[0]) * n[0] + (e.b[1] - e.a[1]) * n[1] > 0 else -1.0
    else:
        sign = 1.0 if (mid0[0] - center[0]) * n[0] + (mid0[1] - center[1]) * n[1] >= 0 else -1.0
    nout = (sign * n[0], sign * n[1])
    size = _shown_size(label, scale)
    width = text_width(label.text, size)
    step = STEP_PX / scale
    past = (LABEL_GAP + TICK / 2) * annotation_scale(size)  # a label's near edge beyond an end
    first = None
    for k in range(MAX_STEPS + 1):
        g = group if k == 0 else _stepped(group, u, nout, k * STEP_OUT_PX / scale)
        text = next(i for i in g.items if isinstance(i, Text))
        main = max((i for i in g.items if isinstance(i, Line) and math.dist(i.a, i.b) > 0
                    and abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9),
                   key=lambda i: math.dist(i.a, i.b))
        mid = ((main.a[0] + main.b[0]) / 2, (main.a[1] + main.b[1]) / 2)
        field = field_for(segments([g]))
        side = (text.at[0] - mid[0]) * n[0] + (text.at[1] - mid[1]) * n[1]
        away = n if side >= 0 else (-n[0], -n[1])
        if k and not all(field.line_clear(seg) for seg in segments([g])):
            continue  # a stepped dimension's own lines keep 2 px from the labels, too
        # a stepped dimension's label is tried on its own side, and on the far side of the line
        # (the side its extension lines go to), never on the side of the frame
        on_far_side = away[0] * nout[0] + away[1] * nout[1] > 0
        for flipped in ((False,) if k == 0 or on_far_side else (False, True)):
            start = text if not flipped else _shift(text, n, -side)
            direction = away if not flipped else nout
            placed = field.moved_away(start, direction)
            if first is None:
                first = _with(g, text, placed)
            found = _place(g, text, placed, main, mid, u, field, center, width, past, step)
            if found is not None:
                return found
    return first


def _place(g: Marked, text: Text, placed: Text, main: Line, mid: Point, u: Point, field: _Field,
           center: Point, width: float, past: float, step: float) -> Marked | None:
    """`g` with its label `text` at `placed` if that is clear, else slid along the line to the
    nearest clear place, else just past an end (the end away from `center` first) with the line
    drawn on under it (which keeps 2 px from other groups' lines); None if there is no such place."""
    if field.clear(placed):
        return _with(g, text, placed)

    def along(p: Point) -> float:  # position on the line, from its middle
        return (p[0] - mid[0]) * u[0] + (p[1] - mid[1]) * u[1]

    lo, hi = sorted((along(main.a), along(main.b)))
    ends = sorted((main.a, main.b), key=lambda p: -math.dist(p, center))  # farthest first
    here = along(placed.at)
    lead = 1.0 if along(ends[0]) > 0 else -1.0
    last = int(max(0.0, hi - lo - width) / 2 / step)  # the farthest slide, in steps
    # The nearest clear place is the first in the order: a step out, the end's side first. Each
    # side is searched on its own, the second no farther than the first found (if equally far
    # the first side wins).
    found = None
    for sgn in (lead, -lead):
        got = _slide(field, placed, u, sgn, step, here, lo + width / 2, hi - width / 2,
                     last if found is None else found[0])
        if got is not None and (found is None or got[0] < found[0]):
            found = got
    if found is not None:
        return _with(g, text, found[1])
    for end in ends:
        sgn = 1.0 if along(end) > 0 else -1.0
        moved = _shift(placed, u, along(end) + sgn * (past + width / 2) - here)
        tip = (end[0] + sgn * (past + width) * u[0], end[1] + sgn * (past + width) * u[1])
        if field.clear(moved) and field.line_clear((end, tip)) \
                and field.apart_from_lines((end, tip)):
            longer = Line(tip, main.b, main.style) if end == main.a \
                else Line(main.a, tip, main.style)
            return _with(g, text, moved, main, longer)
    return None


def _slide(field: _Field, placed: Text, u: Point, sgn: float, step: float, here: float,
           low: float, high: float, last: int) -> tuple[int, Text] | None:
    """The first clear place for the label `placed` moved j * `step` along the unit `u`, in the
    direction `sgn`, for j = 1 .. `last` with `low` <= `here` + that <= `high`, as (j, the
    label there); None if there is none. A line that stops the label stops it in a run of steps
    (the least distance to a line is a convex function of the position), so the run is found
    from its two ends and not step by step."""
    def at(j: int) -> Text | None:
        s = sgn * j * step
        return _shift(placed, u, s) if low <= here + s <= high else None

    j = 1
    while j <= last:
        moved = at(j)
        if moved is None:
            j += 1
            continue
        stopper = field.stopper(moved)
        if stopper is None:
            if field.labels_clear(moved):
                return j, moved
            j += 1
            continue
        blocked, jump = j, 1  # the last step known to be stopped; stopped steps are a run
        while blocked + jump <= last and (m := at(blocked + jump)) is not None \
                and field.stopped_by(m, stopper):
            blocked += jump
            jump *= 2
        out = min(blocked + jump, last + 1)  # no step beyond is known to be stopped
        while out - blocked > 1:
            mid = (blocked + out) // 2
            if (m := at(mid)) is not None and field.stopped_by(m, stopper):
                blocked = mid
            else:
                out = mid
        j = blocked + 1
    return None


def _angle_group(group: Marked, scale: float, field_for) -> Marked:
    """An angle dimension's group with its label 2 px off its own lines and arc, moved on out
    along its mid angle to the nearest place clear of the others if it is not."""
    label = next(i for i in group.items if isinstance(i, Text))
    arc = next(i for i in group.items if isinstance(i, Arc))
    mid = math.radians((arc.start_deg + arc.end_deg) / 2)
    away = (math.cos(mid), math.sin(mid))
    field = field_for(segments([group]))
    placed = field.moved_away(label, away)
    for j in range(int(OUTSIDE_PX / STEP_PX) + 1):
        moved = _shift(placed, away, j * STEP_PX / scale)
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
    pieces = [([], _pieces(i)[1]) if getattr(i, "tag", None) == TIRE_ARCS else _pieces(i)
              for i in top]
    seg, txt = [p[0] for p in pieces], [p[1] for p in pieces]
    x0, y0, x1, y1 = _bounds([p for i in top for p in item_points(i)])
    center = ((x0 + x1) / 2, (y0 + y1) / 2)
    grid = _Grid(_CELL)
    boxes: dict[int, tuple] = {}
    for i, segs in enumerate(seg):
        grid.put(i, segs)
    dims = [isinstance(i, Marked) and i.tag in LENGTH_TAGS + ANGLE_TAGS for i in top]
    for i, item in enumerate(top):
        if not dims[i]:
            continue
        # a label to be placed later keeps clear of this one when its turn comes
        others = _Others([t for j, ts in enumerate(txt) if j != i and (j < i or not dims[j])
                          for t in ts], scale, boxes)

        def field_for(own, i=i, others=others):
            return _Field(scale, own, grid, i, others)

        new = (_angle_group(item, scale, field_for) if item.tag in ANGLE_TAGS
               else _length_group(item, scale, field_for, center))
        if new is not item:
            top[i] = new
            seg[i], txt[i] = segments([new]), _texts([new])
            grid.put(i, seg[i])
    return top
