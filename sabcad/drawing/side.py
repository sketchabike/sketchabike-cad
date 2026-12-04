# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Side elevation of a solved frame (FR-18, FR-22): page 2 of the layout sheet at 1:1,
and page 1, the overview, at 1:N (FR-17).

Model (x, z) maps to drawing (x, y); y (left/right) is dropped. Drawn, all at 1:1:
- centre lines (style centre) of the four main tubes, one chainstay, one seat stay and
  one fork blade in projection (left and right coincide), and the steering axis from the
  rake foot point up through the head tube to the steerer top;
- outlines (style outline): each tube's two edges at +-OD/2, trimmed where it meets the
  tube or BB shell it joins; head tube, seat tube top and steerer top capped; the BB shell
  as a circle of its OD; stays and blades run to the axle (dropouts are not drawn);
- axle marks at both axles; no wheels (FR-4);
- the FR-18 dimensions and angles, labelled with values measured from the solved frame:
  lengths "<value>mm" (named only for Stack, Reach and WB), angles "<value>°". Labels are
  laid out for the text size asked for: FR-21's 3.5 mm on the 1:1 page, 3 x N mm for the
  overview, which is then scaled to 1:N so its text is 3 mm on the paper (FR-17). Gaps,
  ticks and the clearances that keep labels off the tubes grow with the text.
- dimension and extension lines broken where they would pass behind another dimension's
  label (FR-18, dims.break_dim_lines).

Every group is a marked-content sequence: Centre<Tube>, Outline<Tube>, SteeringAxis,
Axle<Name>, Dim<Name>, so the PDF can be checked item by item.
"""

import math

from sabcad.drawing.dims import (
    AXLE_CROSS,
    angle_dim,
    annotation_scale,
    axle_mark,
    break_dim_lines,
    deg_label,
    label_depth,
    linear_dim,
    mm_label,
)
from sabcad.drawing.primitives import (
    TEXT_SIZE,
    Circle,
    Line,
    Marked,
    Point,
    Polyline,
    Text,
    View,
    bbox,
    item_points,
    text_box,
)
from sabcad.model import Frame

# Dimension placement, mm from the feature (chosen by visual check of the drawn page at
# 3.5 mm text). The offsets of dimensions whose label sits between the line and a tube
# are at least these, and more for larger text (_clear_of), so labels stay clear of the
# tubes at any text size (FR-17, FR-18).
TT_CLEAR = 15.0  # above the top tube, clear of the seat tube top and steerer top
ST_OFFSET = 45.0  # behind the seat tube
HT_OFFSET = 45.0  # in front of the head tube
FORK_OFFSET = 70.0  # in front of the fork blade (clear of the HT dimension's end)
RAKE_OFFSET = 20.0  # below the axle, along the steering axis
CS_OFFSET = 40.0  # below the chainstay, at least
CS_CLEAR = 3.0  # the chainstay label this far below the BB drop dimension's BB-height line
LABEL_CLEAR = 2.0  # a label this far at least from the tube it sits beside
BB_DROP_BEHIND = 40.0  # behind the rear axle
STA_RADIUS = 120.0
HTA_RADIUS = 50.0
OUTER_GAP = 30.0  # stack, reach and wheelbase: this far outside everything else

# Which tube the seat stays end on, per layout (PRD 5.4).
STAY_TOP_ON = {"diamond": "seat_tube", "hellenic": "top_tube"}


def _xz(node) -> Point:
    return (node[0], node[2])


def _tag(name: str) -> str:
    """top_tube -> TopTube; chainstay_l -> Chainstay (side drawing shows one of a pair)."""
    base = name.removesuffix("_l")
    return "".join(w.capitalize() for w in base.split("_"))


class _Body:
    """A tube in the side view: centre line a->b and radius r. A tapered tube has a
    `profile`, (distance from a, radius) pairs from 0 to its length, straight between
    them; its `r` is then its largest radius, which is what clearances are measured from."""

    def __init__(self, a: Point, b: Point, r: float,
                 profile: list[tuple[float, float]] | None = None):
        self.a, self.b, self.r = a, b, r
        self.profile = profile
        if profile:
            self.r = max(radius for _, radius in profile)
        self.length = math.dist(a, b)
        if self.length == 0:
            raise ValueError("a drawn tube needs non-zero length")
        self.u = ((b[0] - a[0]) / self.length, (b[1] - a[1]) / self.length)
        self.n = (-self.u[1], self.u[0])

    def r_at(self, d: float) -> float:
        """The radius a distance d along the centre line from a."""
        if not self.profile:
            return self.r
        for (d0, r0), (d1, r1) in zip(self.profile, self.profile[1:]):
            if d <= d1:
                return r0 if d1 == d0 else r0 + (r1 - r0) * (d - d0) / (d1 - d0)
        return self.profile[-1][1]

    def edge(self, side: int) -> tuple[Point, Point]:
        """The edge's two ends (a straight tube's whole edge)."""
        if self.profile:
            (_, p0), *_, (_, p1) = self.edge_points(side)
            return p0, p1
        off = side * self.r
        return ((self.a[0] + off * self.n[0], self.a[1] + off * self.n[1]),
                (self.b[0] + off * self.n[0], self.b[1] + off * self.n[1]))

    def edge_points(self, side: int, t0: float | None = None,
                    t1: float | None = None) -> list[tuple[float, Point]]:
        """The edge as (distance along the centre line, point) pairs, from t0 (default 0) to
        t1 (default the length), with a point wherever the profile bends between them."""
        t0, t1 = 0.0 if t0 is None else t0, self.length if t1 is None else t1
        inner = [d for d, _ in (self.profile or ()) if t0 < d < t1]

        def point(d: float) -> Point:
            off = side * self.r_at(d)
            x, y = self.b if d == self.length else (self.a[0] + d * self.u[0],
                                                    self.a[1] + d * self.u[1])
            return (x + off * self.n[0], y + off * self.n[1])

        return [(d, point(d)) for d in [t0, *inner, t1]]

    def side_of(self, p: Point) -> int:
        """+1 if p is left of the centre line, else -1."""
        return 1 if (p[0] - self.a[0]) * self.n[0] + (p[1] - self.a[1]) * self.n[1] > 0 else -1


def _tube_body(frame: Frame, tube, a: Point, b: Point, f0: float = 0.0,
               f1: float = 1.0) -> _Body:
    """The tube drawn from a to b, its projection of the part f0..f1 of the tube (the
    fractions of sabcad.tapers.outline_profile), with its profile when it tapers."""
    from sabcad.tapers import outline_profile
    profile = outline_profile(frame, tube, f0, f1)
    length = math.dist(a, b)
    return _Body(a, b, tube.od / 2,
                 None if profile is None else [(f * length, od / 2) for f, od in profile])


def _t_on_body_edge(p0: Point, u: Point, receiver: _Body, toward: Point) -> float | None:
    """Parameter t on p0 + t u where it meets the receiver's edge facing `toward`."""
    side = receiver.side_of(toward)
    q, _ = receiver.edge(side)
    denom = u[0] * receiver.n[0] + u[1] * receiver.n[1]
    if abs(denom) < 1e-9:
        return None
    return ((q[0] - p0[0]) * receiver.n[0] + (q[1] - p0[1]) * receiver.n[1]) / denom


def _t_leaving_circle(p0: Point, u: Point, centre: Point, r: float) -> float | None:
    """Largest t where p0 + t u crosses the circle (leaving it)."""
    w = (centre[0] - p0[0], centre[1] - p0[1])
    along = w[0] * u[0] + w[1] * u[1]
    perp2 = w[0] ** 2 + w[1] ** 2 - along ** 2
    if perp2 >= r * r:
        return None
    return along + math.sqrt(r * r - perp2)


def _trim(body: _Body, side: int, start, end) -> tuple[Point, Point]:
    """One edge of `body`, trimmed at the start/end receivers (None, _Body or circle)."""
    p0, p1 = body.edge(side)
    u, length = body.u, body.length
    t0, t1 = 0.0, length

    def hit(receiver, toward):
        if receiver is None:
            return None
        if isinstance(receiver, _Body):
            return _t_on_body_edge(p0, u, receiver, toward)
        centre, r = receiver
        return _t_leaving_circle(p0, u, centre, r)

    t = hit(start, body.b)
    if t is not None and 0 <= t < length:
        t0 = t
    if isinstance(end, _Body):
        t = hit(end, body.a)
        if t is not None and t0 < t <= length:
            t1 = t
    return ((p0[0] + t0 * u[0], p0[1] + t0 * u[1]), (p0[0] + t1 * u[0], p0[1] + t1 * u[1]))


def _crossing(p: Point, q: Point, c: Point, d: Point) -> float | None:
    """Where the segment p -> q meets the line through c -> d, as a fraction of p -> q."""
    ex, ey, fx, fy = q[0] - p[0], q[1] - p[1], d[0] - c[0], d[1] - c[1]
    denom = ex * fy - ey * fx
    if abs(denom) < 1e-12:
        return None
    s = ((c[0] - p[0]) * fy - (c[1] - p[1]) * fx) / denom
    return s if 0 <= s <= 1 else None


def _receiver_line(receiver: _Body, toward: Point) -> list[Point]:
    """The receiver's edge facing `toward`, its first and last segments running on without
    end: as a line, which is all a straight receiver is."""
    pts = [p for _, p in receiver.edge_points(receiver.side_of(toward))]
    far = 1e6
    first = (pts[0][0] - far * receiver.u[0], pts[0][1] - far * receiver.u[1])
    last = (pts[-1][0] + far * receiver.u[0], pts[-1][1] + far * receiver.u[1])
    return [first, pts[0], *pts[1:-1], pts[-1], last] if len(pts) > 1 else pts


def _circle_ts(p: Point, q: Point, centre: Point, r: float) -> list[float]:
    """The fractions of the segment p -> q where it crosses the circle."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    wx, wy = p[0] - centre[0], p[1] - centre[1]
    a, b, c = dx * dx + dy * dy, 2 * (wx * dx + wy * dy), wx * wx + wy * wy - r * r
    disc = b * b - 4 * a * c
    if a == 0 or disc < 0:
        return []
    roots = [(-b - math.sqrt(disc)) / (2 * a), (-b + math.sqrt(disc)) / (2 * a)]
    return [s for s in roots if 0 <= s <= 1]


def _trim_edge(body: _Body, side: int, start, end) -> list[Point]:
    """One edge of a tapered `body` (or one meeting a tapered receiver) as a polyline,
    trimmed at the start and end receivers (None, _Body or circle). The same rules as
    `_trim`, along the profile: the start receiver trims at the edge's first meeting with
    its facing edge, the end receiver at its first meeting after that, a circle at the
    last place the edge leaves it."""
    pts = body.edge_points(side)

    def meetings(receiver, toward) -> list[float]:
        """Distances along the body where its edge meets the receiver, in order."""
        found = []
        for (d0, p), (d1, q) in zip(pts, pts[1:]):
            if isinstance(receiver, _Body):
                line = _receiver_line(receiver, toward)
                fractions = [s for c, d in zip(line, line[1:])
                             if (s := _crossing(p, q, c, d)) is not None
                             and _on_segment(p, q, s, c, d)]
            else:
                fractions = _circle_ts(p, q, *receiver)
            found += [d0 + s * (d1 - d0) for s in fractions]
        return sorted(found)

    t0, t1 = 0.0, body.length
    if start is not None:
        found = meetings(start, body.b)
        if isinstance(start, _Body):
            found = [t for t in found if 0 <= t < body.length][:1]
        else:
            found = [found[-1]] if found and found[-1] < body.length else []
        t0 = found[0] if found else t0
    if isinstance(end, _Body):
        found = [t for t in meetings(end, body.a) if t0 < t <= body.length]
        t1 = found[0] if found else t1
    return [p for _, p in body.edge_points(side, t0, t1)]


def _on_segment(p: Point, q: Point, s: float, c: Point, d: Point) -> bool:
    """Whether the point at fraction s of p -> q is within the segment c -> d."""
    x, y = p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1])
    fx, fy = d[0] - c[0], d[1] - c[1]
    k = ((x - c[0]) * fx + (y - c[1]) * fy) / (fx * fx + fy * fy)
    return -1e-9 <= k <= 1 + 1e-9


def _tapered(*bodies) -> bool:
    return any(isinstance(b, _Body) and b.profile for b in bodies)


def _outline(body: _Body, start=None, end=None, caps: tuple[bool, bool] = (False, False)):
    """Both edges (trimmed) and the requested square end caps. A tapered tube's edges are
    polylines along its profile, with no zero-length segment."""
    if not _tapered(body, start, end):
        left = _trim(body, 1, start, end)
        right = _trim(body, -1, start, end)
        items = [Line(*left, "outline"), Line(*right, "outline")]
        ends = [(left[0], right[0]), (left[1], right[1])]
    else:
        left, right = (_trim_edge(body, s, start, end) for s in (1, -1))
        items = [Line(p, q, "outline") for edge in (left, right)
                 for p, q in zip(edge, edge[1:]) if math.dist(p, q) > 1e-9]
        ends = [(left[0], right[0]), (left[-1], right[-1])]
    items += [Line(*ends[i], "outline") for i in (0, 1) if caps[i]]
    return items


def _deg_from_back(p_from: Point, p_to: Point) -> float:
    """Angle above horizontal of the line p_from -> p_to that rises to the rear."""
    return math.degrees(math.atan2(p_to[1] - p_from[1], -(p_to[0] - p_from[0])))


def side_view(frame: Frame, bb_shell_od: float | None = None,
              text_size: float = TEXT_SIZE) -> View:
    """The side elevation of `frame`: geometry, axle marks and FR-18 dimensions, with the
    labels laid out for `text_size` (mm, in the drawing's own units).

    The Frame carries no BB shell; given `bb_shell_od`, the shell is drawn as a circle and
    the seat tube, down tube and chainstay outlines end on it, else they run to the BB.
    """
    n = {k: _xz(v) for k, v in frame.nodes.items()}
    tubes = {t.name: t for t in frame.tubes}
    num = frame.numbers

    def body(name: str) -> _Body:
        t = tubes[name]
        return _tube_body(frame, t, n[t.start], n[t.end])

    tt, dt, st, ht = (body(t) for t in ("top_tube", "down_tube", "seat_tube", "head_tube"))
    cs, ss, fb = (body(t) for t in ("chainstay_l", "seat_stay_l", "fork_blade_l"))
    if frame.layout not in STAY_TOP_ON:
        raise ValueError(f"no side drawing for layout {frame.layout!r}")
    stay_on = {"seat_tube": st, "top_tube": tt}[STAY_TOP_ON[frame.layout]]
    shell = (n["bb"], bb_shell_od / 2) if bb_shell_od else None

    items: list = []
    # Centre lines (FR-18, FR-22): full node-to-node lengths.
    for name, b in (("top_tube", tt), ("down_tube", dt), ("seat_tube", st), ("head_tube", ht),
                    ("chainstay_l", cs), ("seat_stay_l", ss), ("fork_blade_l", fb)):
        items.append(Marked("Centre" + _tag(name), [Line(b.a, b.b, "centre")]))

    # Steering axis: rake foot point -> crown race -> head tube bottom; head tube top ->
    # steerer top. The head tube's own centre line fills the gap (no overlapping dashes).
    axis_up = _unit_between(n["crown_race"], n["head_tube_top"])
    fwd = (axis_up[1], -axis_up[0])  # perpendicular, pointing forward
    fa = n["front_axle"]
    rake = (fa[0] - n["crown_race"][0]) * fwd[0] + (fa[1] - n["crown_race"][1]) * fwd[1]
    foot = (fa[0] - rake * fwd[0], fa[1] - rake * fwd[1])
    lower = [foot, n["crown_race"]] + ([n["head_tube_bottom"]]
                                       if n["head_tube_bottom"] != n["crown_race"] else [])
    axis = [Polyline(lower, "centre")]
    if n["steerer_top"] != n["head_tube_top"]:
        axis.append(Line(n["head_tube_top"], n["steerer_top"], "centre"))
    items.append(Marked("SteeringAxis", axis))

    # Outlines (FR-18): edges at +-OD/2, trimmed at the joint they butt against.
    items += [
        Marked("OutlineHeadTube", _outline(ht, caps=(True, True))),
        Marked("OutlineSeatTube", _outline(st, start=shell, caps=(False, True))),
        Marked("OutlineTopTube", _outline(tt, start=st, end=ht)),
        Marked("OutlineDownTube", _outline(dt, start=shell, end=ht)),
        Marked("OutlineChainstay", _outline(cs, start=shell)),
        Marked("OutlineSeatStay", _outline(ss, start=stay_on)),
        Marked("OutlineForkBlade", _outline(fb, caps=(True, False))),
    ]
    if shell:
        items.append(Marked("OutlineBbShell", [Circle(*shell, "outline")]))
    steerer = tubes["steerer"]
    if n["steerer_top"] != n["head_tube_top"]:
        visible = _tube_body(frame, steerer, n["head_tube_top"], n["steerer_top"],
                             math.dist(frame.nodes[steerer.start],
                                       frame.nodes["head_tube_top"])
                             / math.dist(frame.nodes[steerer.start], frame.nodes[steerer.end]))
        items.append(Marked("OutlineSteerer", _outline(visible, caps=(False, True))))

    items.append(Marked("AxleRear", axle_mark(n["rear_axle"])))
    items.append(Marked("AxleFront", axle_mark(fa)))

    radius = {"seat_tube": st.r, "head_tube": ht.r, "fork": fb.r, "chainstay": cs.r}
    items += _dimensions(items, n, num, foot, rake, fwd, radius, text_size)
    return View("side", break_dim_lines(items))


def _unit_between(a: Point, b: Point) -> Point:
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d)


def _clear_of(base: float, reach: float, size: float) -> float:
    """A dimension line's distance from the line through what it measures: `base`, or,
    for larger text, enough for a label of `size` between the two to stay LABEL_CLEAR
    (scaled with the text) off a feature reaching `reach` towards the line (a tube's
    radius; 0 for a bounding box). For 3.5 mm text and tubes up to 60 mm OD `base` is
    always the larger."""
    return max(base, reach + label_depth(size) + LABEL_CLEAR * annotation_scale(size))


def _chainstay_dim(ra: Point, bb: Point, r: float, size: float) -> list:
    """The chainstay dimension below the chainstay (radius `r`). Its label sits between the
    line and the chainstay (FR-18), so the line goes low enough that the label stays clear
    of the stay and CS_CLEAR (scaled with the text) below the BB drop dimension's extension
    line, which runs back from the BB at BB height."""
    label = mm_label(math.dist(ra, bb))
    offset = _clear_of(CS_OFFSET, r, size)
    dim = linear_dim(ra, bb, -offset, label, size=size)
    [text] = [i for i in dim if isinstance(i, Text)]
    lift = max(y for _, y in text_box(text)) - (bb[1] - CS_CLEAR * annotation_scale(size))
    if lift <= 0:
        return dim
    cos_slope = abs(bb[0] - ra[0]) / math.dist(ra, bb)  # moving the line by d lowers it d cos
    return linear_dim(ra, bb, -(offset + lift / cos_slope), label, size=size)


def _dimensions(geometry: list, n: dict, num: dict, foot: Point, rake: float, fwd: Point,
                radius: dict, size: float) -> list:
    """FR-18 dimensions and angles, labelled in text of `size`; `radius` holds the radii
    of the tubes whose dimension labels sit beside them. Local ones first; stack, reach and
    wheelbase then go outside the bounding box of everything drawn so far."""
    bb, ra, fa = n["bb"], n["rear_axle"], n["front_axle"]
    crown, top = n["crown_race"], n["head_tube_top"]
    sta = _deg_from_back(bb, n["seat_tube_top"])
    hta = _deg_from_back(crown, top)

    # The TT dimension goes above the top tube, clear of everything at its two ends.
    ends = [p for item in geometry if isinstance(item, Marked)
            and item.tag in ("OutlineSeatTube", "OutlineHeadTube", "OutlineSteerer")
            for p in item_points(item)]
    tt_dir = _unit_between(n["st_tt"], n["tt_ht"])
    tt_up = (-tt_dir[1], tt_dir[0])
    tt_offset = TT_CLEAR + max((p[0] - n["st_tt"][0]) * tt_up[0]
                               + (p[1] - n["st_tt"][1]) * tt_up[1] for p in ends)

    # FR-18 label text: a length is "<value>mm", named only where the number alone would be
    # ambiguous (Stack, Reach, WB); an angle is "<value>°".
    dims = {
        "TopTube": linear_dim(n["st_tt"], n["tt_ht"], tt_offset,
                              mm_label(num["tube_length:top_tube"]), size=size),
        "SeatTube": linear_dim(bb, n["seat_tube_top"],
                               _clear_of(ST_OFFSET, radius["seat_tube"], size),
                               mm_label(num["tube_length:seat_tube"]), size=size),
        "HeadTube": linear_dim(n["head_tube_bottom"], top,
                               -_clear_of(HT_OFFSET, radius["head_tube"], size),
                               mm_label(num["tube_length:head_tube"]), size=size),
        "Fork": linear_dim(fa, crown, -_clear_of(FORK_OFFSET, radius["fork"], size),
                           mm_label(math.dist(fa, crown)), size=size),
        # The axle mark's arm is what reaches towards the rake dimension.
        "Rake": linear_dim(foot, fa, -_clear_of(RAKE_OFFSET, AXLE_CROSS / 2, size),
                           mm_label(rake), direction=fwd, size=size),
        "Chainstay": _chainstay_dim(ra, bb, radius["chainstay"], size),
        "BbDrop": linear_dim(bb, ra, bb[0] - ra[0] + BB_DROP_BEHIND, mm_label(ra[1] - bb[1]),
                             direction=(0, 1), size=size),
        "SeatAngle": [Line(bb, (bb[0] - STA_RADIUS - 5, bb[1]), "dim")]
        + angle_dim(bb, 180 - sta, 180, STA_RADIUS, deg_label(sta), size=size),
        "HeadAngle": [Line(foot, (foot[0] - HTA_RADIUS - 5, foot[1]), "dim")]
        + angle_dim(foot, 180 - hta, 180, HTA_RADIUS, deg_label(hta), size=size),
    }
    items = [Marked("Dim" + k, v) for k, v in dims.items()]

    # Outer dimensions, placed against the bounding box of the geometry and local dims.
    # Stack's label (vertical, left of its line) and WB's (above its line) face the
    # drawing, so their gap must hold the label; Reach's sits above its line, outside.
    xmin, ymin, xmax, ymax = bbox(geometry + items)
    facing = _clear_of(OUTER_GAP, 0.0, size)
    items.append(Marked("DimStack", linear_dim(
        bb, top, -(xmax + facing - bb[0]), "Stack " + mm_label(num["stack"]),
        direction=(0, 1), size=size)))
    items.append(Marked("DimReach", linear_dim(
        bb, top, ymax + OUTER_GAP - bb[1], "Reach " + mm_label(num["reach"]),
        direction=(1, 0), size=size)))
    items.append(Marked("DimWheelbase", linear_dim(
        ra, fa, ymin - facing - ra[1], "WB " + mm_label(num["wheelbase"]),
        direction=(1, 0), size=size)))
    return items
