# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Dimensions, angle marks and axle marks for the layout sheets (FR-18, FR-19, FR-21).

All in mm, y up, built from the primitives. A linear dimension's text runs along its
dimension line, turned upright, centered on it and LABEL_GAP clear of it, on the side the
text's top faces; a label longer than the span goes on the side away from the features
instead, where the extension lines do not reach. Angle labels are horizontal, their whole
box beyond the arc. Labels are placed for their own text size: FR-21's 3.5 mm by default,
3 x N mm for the overview drawn at 1:N (FR-17). The sizes below are for 3.5 mm text and
grow in proportion to the text (annotation_scale), so the overview's ticks and gaps read
on paper and the 1:1 pages keep exactly these values.

A dimension or extension line is broken where it would pass behind another group's label
(break_dim_lines, FR-18); tube outlines and center lines never are.
"""

import math

from dataclasses import replace

from sabcad.drawing.primitives import (
    TEXT_SIZE,
    Arc,
    Circle,
    Line,
    Marked,
    Point,
    Text,
    text_direction,
    text_start,
    text_width,
)

EXT_GAP = 1.5  # extension line starts this far from the feature
EXT_OVERSHOOT = 2.0  # and ends this far past the dimension line
TICK = 3.0  # oblique (45 degree) tick across each end of a dimension line
# Dimension line or arc to the nearest edge of its label. Larger than EXT_OVERSHOOT, so a
# dimension's own extension lines never reach its label, however short the dimension.
LABEL_GAP = 3.0
# Clear space kept around another group's label where a dimension line is broken: 1.2 mm
# at 3.5 mm text, so at least 1 mm on the paper of every page (1.03 mm around the
# overview's 3 mm labels).
BREAK_CLEAR = 1.2
AXLE_RADIUS = 3.0
AXLE_CROSS = 10.0


def annotation_scale(size: float) -> float:
    """How much the dimension sizes above grow for labels of `size` (1 at 3.5 mm)."""
    return size / TEXT_SIZE


def label_depth(size: float) -> float:
    """From a dimension line to the far edge of its label's box, for text of `size`: the
    label gap and the box's 1.25 x size height."""
    return LABEL_GAP * annotation_scale(size) + 1.25 * size


def _unit(dx: float, dy: float) -> Point:
    length = math.hypot(dx, dy)
    if length == 0:
        raise ValueError("a dimension needs a non-zero direction")
    return dx / length, dy / length


def _add(p: Point, d: Point, k: float = 1.0) -> Point:
    return p[0] + k * d[0], p[1] + k * d[1]


def mm_label(value: float) -> str:
    """A length's label text (FR-18): its value to 0.1 and "mm", no space."""
    return f"{value:.1f}mm"


def deg_label(value: float) -> str:
    """An angle's label text (FR-18): its value to 0.1 and "°"."""
    return f"{value:.1f}°"


VERTICAL_SNAP = 1e-9  # degrees: a line this close to vertical has text at exactly 90


def upright(deg: float) -> float:
    """The angle of text along a line at `deg`, turned to read upright: (-90, 90]. A line
    within VERTICAL_SNAP of vertical reads bottom to top, at 90."""
    turned = math.fmod(deg, 180.0)
    if turned <= -90:
        turned += 180
    elif turned > 90:
        turned -= 180
    if abs(abs(turned) - 90) < VERTICAL_SNAP:
        return 90.0
    return turned + 0.0  # no -0.0


def along_label(A: Point, B: Point, u: Point, outer: Point, text: str,
                size: float = TEXT_SIZE, gap: float | None = None) -> Text:
    """The label of the dimension line A-B (unit direction `u`, A == B allowed): along the
    line, turned upright, centered on it, its box the label gap (LABEL_GAP, scaled with
    `size`; or `gap` mm) clear of it on the side its top faces; or on the `outer` side (unit normal away
    from the features) if the label is longer than A-B and its top faces the features.

    The box (primitives.text_box) is 1.25 x size high, from 0.25 x size below the baseline.
    """
    angle = upright(math.degrees(math.atan2(u[1], u[0])))
    a = math.radians(angle)
    up = (-math.sin(a), math.cos(a))
    moves = (text_width(text, size) > math.dist(A, B)
             and up[0] * outer[0] + up[1] * outer[1] < 0)
    # Baseline gap + descender above the line, or gap + ascender below it.
    gap = LABEL_GAP * annotation_scale(size) if gap is None else gap
    rise = -(gap + size) if moves else gap + 0.25 * size
    mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
    return Text(_add(mid, up, rise), text, size=size, anchor="middle", angle_deg=angle)


def label_at(point: Point, direction: Point, text: str, gap: float | None = None,
             size: float = TEXT_SIZE) -> Text:
    """Horizontal text of `size` whose box lies wholly `gap` (default: the label gap,
    LABEL_GAP scaled with `size`) beyond `point` in the unit `direction`.

    The box (primitives.item_points) is w wide and 1.25 x size high; its extent along
    the direction is |dx| w/2 + |dy| h/2 from its center.
    """
    if gap is None:
        gap = LABEL_GAP * annotation_scale(size)
    w, h = text_width(text, size), 1.25 * size
    dx, dy = direction
    reach = gap + abs(dx) * w / 2 + abs(dy) * h / 2
    cx, cy = _add(point, direction, reach)
    # Box center is 0.375 x size above the baseline (box: -0.25 .. +1.0 x size).
    return Text((cx, cy - 0.375 * size), text, size=size, anchor="middle")


def linear_dim(a: Point, b: Point, offset: float, label: str,
               direction: Point | None = None, size: float = TEXT_SIZE,
               gap: float | None = None) -> list:
    """Dimension from a to b: extension lines, dimension line, tick ends, label.

    Without `direction` the dimension is aligned with a->b. With it (e.g. (1, 0) for a
    horizontal dimension) it measures along that direction. The dimension line lies
    `offset` from a along the left normal of the direction (negative: right side);
    the label, of text `size`, runs along it (along_label); the offset's side is the
    outer side. Extension gaps, overshoot and ticks scale with `size`. `gap` is the label's
    gap from the line where it is not the label gap.
    """
    k = annotation_scale(size)
    u = _unit(*direction) if direction is not None else _unit(b[0] - a[0], b[1] - a[1])
    n = (-u[1], u[0])
    level = a[0] * n[0] + a[1] * n[1] + offset  # dimension line: n . p == level
    side = 1.0 if offset >= 0 else -1.0

    items: list = []
    ends = []
    for p in (a, b):
        s = level - (p[0] * n[0] + p[1] * n[1])  # signed distance p -> dimension line
        end = _add(p, n, s)
        ends.append(end)
        if abs(s) > EXT_GAP * k:
            sign = 1.0 if s > 0 else -1.0
            items.append(Line(_add(p, n, sign * EXT_GAP * k),
                              _add(end, n, sign * EXT_OVERSHOOT * k), "dim"))
    A, B = ends
    items.append(Line(A, B, "dim"))
    t = ((u[0] + n[0]) / math.sqrt(2), (u[1] + n[1]) / math.sqrt(2))
    for end in ends:
        items.append(Line(_add(end, t, -TICK * k / 2), _add(end, t, TICK * k / 2), "dim"))
    items.append(along_label(A, B, u, (side * n[0], side * n[1]), label, size, gap))
    return items


def angle_dim(vertex: Point, from_deg: float, to_deg: float, radius: float,
              label: str, size: float = TEXT_SIZE) -> list:
    """Arc of `radius` at `vertex`, counter-clockwise from from_deg to to_deg, with its
    label (text `size`) outside the arc at the mid angle. The rays themselves are drawn by
    the caller.

    The label's box is placed as label_at places it, but the Text is anchored at the box's
    edge facing the arc (its end if the label lies to the left of the arc, its start if to
    the right, its middle if straight above or below) and, on the baseline, at the box's
    bottom edge, so that a label enlarged on screen (FR-28) grows away from the arc when it lies
    above the arc (the mid angle between 0 and 180 degrees), as every angle of the drawings
    does: ink grows up from the baseline, and a label below its arc would grow up toward it."""
    mid = math.radians((from_deg + to_deg) / 2)
    d = (math.cos(mid), math.sin(mid))
    box = label_at(_add(vertex, d, radius), d, label, size=size)
    if abs(d[0]) < VERTICAL_SNAP:
        return [Arc(vertex, radius, from_deg, to_deg, "dim"), box]
    half = text_width(label, size) / 2
    anchor, shift = ("start", -half) if d[0] > 0 else ("end", half)
    at = (box.at[0] + shift, box.at[1])
    return [Arc(vertex, radius, from_deg, to_deg, "dim"),
            Text(at, label, size=size, anchor=anchor)]


def axle_mark(center: Point) -> list:
    """Axle position: a 3 mm radius circle and a 10 mm cross centered on the axle."""
    h = AXLE_CROSS / 2
    x, y = center
    return [Circle(center, AXLE_RADIUS, "dim"),
            Line((x - h, y), (x + h, y), "dim"),
            Line((x, y - h), (x, y + h), "dim")]


# --- broken dimension lines (FR-18) ---------------------------------------------------


def _texts(item) -> list[Text]:
    if isinstance(item, Text):
        return [item]
    if isinstance(item, Marked):
        return [t for sub in item.items for t in _texts(sub)]
    return []


def _inside(line: Line, label: Text) -> tuple[float, float] | None:
    """The part (s0, s1) of `line`, as fractions of its length, inside the label's box
    grown by BREAK_CLEAR (scaled with the label) on every side; None if it misses."""
    clear = BREAK_CLEAR * annotation_scale(label.size)
    (ox, oy), (dx, dy) = text_start(label), text_direction(label)
    ux, uy = -dy, dx  # the glyphs' up

    def local(p: Point) -> Point:
        return ((p[0] - ox) * dx + (p[1] - oy) * dy, (p[0] - ox) * ux + (p[1] - oy) * uy)

    (a_along, a_up), (b_along, b_up) = local(line.a), local(line.b)
    s0, s1 = 0.0, 1.0
    bounds = ((a_along, b_along - a_along, -clear, text_width(label.text, label.size) + clear),
              (a_up, b_up - a_up, -0.25 * label.size - clear, label.size + clear))
    for start, delta, low, high in bounds:  # Liang-Barsky, one slab at a time
        if delta == 0:
            if not low < start < high:
                return None
            continue
        t_low, t_high = sorted(((low - start) / delta, (high - start) / delta))
        s0, s1 = max(s0, t_low), min(s1, t_high)
        if s0 >= s1:
            return None
    return s0, s1


def _broken_line(line: Line, labels: list[Text]) -> list[Line]:
    """The line minus its parts behind the labels (the line itself if none)."""
    cuts = sorted(c for c in (_inside(line, t) for t in labels) if c is not None)
    if not cuts:
        return [line]
    (ax, ay), (bx, by) = line.a, line.b

    def at(s: float) -> Point:
        return line.a if s == 0 else line.b if s == 1 else (ax + s * (bx - ax),
                                                           ay + s * (by - ay))

    pieces, start = [], 0.0
    for s0, s1 in cuts + [(1.0, 1.0)]:
        if s0 > start:
            pieces.append(Line(at(start), at(s0), line.style))
        start = max(start, s1)
    return pieces


def _broken(item, labels: list[Text]) -> list:
    if isinstance(item, Line) and item.style == "dim":
        return _broken_line(item, labels)
    if isinstance(item, Marked):
        return [replace(item, items=[p for sub in item.items for p in _broken(sub, labels)])]
    return [item]


ARC_STEP = 0.05  # mm: the steps along an arc at which break_arc looks for a label


def _in_box(label: Text, p: Point, clear: float) -> bool:
    """Whether `p` is inside the label's box grown by `clear` on every side."""
    (ox, oy), (dx, dy) = text_start(label), text_direction(label)
    along = (p[0] - ox) * dx + (p[1] - oy) * dy
    up = -(p[0] - ox) * dy + (p[1] - oy) * dx
    return (-clear < along < text_width(label.text, label.size) + clear
            and -0.25 * label.size - clear < up < label.size + clear)


def break_arc(arc: Arc, labels: list[Text]) -> list[Arc]:
    """The arc minus its parts behind the labels, each label's box grown by BREAK_CLEAR (scaled
    with the label) as for a dimension line (FR-18): the arc itself if none, nothing if the
    labels hide it all. The arc is looked at every ARC_STEP mm along it, and the cut leaves
    that much more clear."""
    sweep = arc.end_deg - arc.start_deg
    steps = max(1, math.ceil(math.radians(sweep) * arc.r / ARC_STEP))

    def hidden(k: int) -> bool:
        a = math.radians(arc.start_deg + sweep * k / steps)
        p = (arc.center[0] + arc.r * math.cos(a), arc.center[1] + arc.r * math.sin(a))
        return any(_in_box(t, p, BREAK_CLEAR * annotation_scale(t.size) + ARC_STEP)
                   for t in labels)

    shown = [not hidden(k) for k in range(steps + 1)]
    if all(shown):
        return [arc]
    out, k = [], 0
    while k <= steps:
        if not shown[k]:
            k += 1
            continue
        first = k
        while k + 1 <= steps and shown[k + 1]:
            k += 1
        if k > first:
            out.append(replace(arc, start_deg=arc.start_deg + sweep * first / steps,
                               end_deg=arc.start_deg + sweep * k / steps))
        k += 1
    return out


def break_dim_lines(items: list) -> list:
    """The drawing's items with every dimension-style line broken where it would pass
    behind the label of another top-level item (another dimension), leaving the label's
    box BREAK_CLEAR clear (FR-18). Outlines and center lines are never broken."""
    labels = [_texts(item) for item in items]
    out = []
    for i, item in enumerate(items):
        others = [t for j, texts in enumerate(labels) if j != i for t in texts]
        out += _broken(item, others)
    return out
