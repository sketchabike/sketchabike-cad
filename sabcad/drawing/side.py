# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Side elevation of a solved frame (FR-18, FR-22): page 2 of the layout sheet at 1:1,
and page 1, the overview, at 1:N (FR-17).

Model (x, z) maps to drawing (x, y); y (left/right) is dropped. Drawn, all at 1:1:
- center lines (style center) of the four main tubes, one chainstay, one seat stay and
  one fork blade in projection (left and right coincide), and the steering axis from the
  rake foot point up through the head tube to the steerer top;
- outlines (style outline): each tube's two edges at +-OD/2, trimmed where it meets the
  tube or BB shell it joins; head tube, seat tube top and steerer top capped; the BB shell
  as a circle of its OD; stays and blades run to the axle (dropouts are not drawn);
- axle marks at both axles; no wheels (FR-4);
- the FR-18 dimensions and angles, labeled with values measured from the solved frame:
  lengths "<value>mm" (named only for Stack, Reach and WB), angles "<value>°". Labels are
  laid out for the text size asked for: FR-21's 3.5 mm on the 1:1 page, 3 x N mm for the
  overview, which is then scaled to 1:N so its text is 3 mm on the paper (FR-17). Gaps,
  ticks and the clearances that keep labels off the tubes grow with the text.
- dimension and extension lines broken where they would pass behind another dimension's
  label (FR-18, dims.break_dim_lines).

Every group is a marked-content sequence: Center<Tube>, Outline<Tube>, SteeringAxis,
Axle<Name>, Dim<Name>, so the PDF can be checked item by item.
"""

import math
from dataclasses import replace

from sabcad.drawing.dims import (
    AXLE_CROSS,
    angle_dim,
    annotation_scale,
    _texts,
    axle_mark,
    break_arc,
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
    arc_points,
    bbox,
    item_points,
    text_box,
)
from sabcad.crown import CROWN_HEIGHT, CROWN_WALL, crown_ods
from sabcad.curves import path_of, polyline
from sabcad.dropouts import (CUT_TO_FIT, TANG_TUBES, SEAM_OVERLAP, _toward, band_pieces, drawn_outline,
                             end_length, has_tang, hidden_by, tang_length, tube_band)
from sabcad.model import Frame
from sabcad.tire import tire_side
from sabcad.wrap import half_path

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
    """A tube in the side view: center line a->b and radius r. A tapered tube has a
    `profile`, (distance from a, radius) pairs from 0 to its length, straight between
    them; its `r` is then its largest radius, which is what clearances are measured from."""

    curved = False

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
        """The radius a distance d along the center line from a."""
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
        """The edge as (distance along the center line, point) pairs, from t0 (default 0) to
        t1 (default the length), with a point wherever the profile bends between them."""
        t0, t1 = 0.0 if t0 is None else t0, self.length if t1 is None else t1
        inner = [d for d, _ in (self.profile or ()) if t0 + 1e-9 < d < t1 - 1e-9]

        def point(d: float) -> Point:
            off = side * self.r_at(d)
            x, y = self.b if d == self.length else (self.a[0] + d * self.u[0],
                                                    self.a[1] + d * self.u[1])
            return (x + off * self.n[0], y + off * self.n[1])

        return [(d, point(d)) for d in [t0, *inner, t1]]

    def side_of(self, p: Point) -> int:
        """+1 if p is left of the center line, else -1."""
        return 1 if (p[0] - self.a[0]) * self.n[0] + (p[1] - self.a[1]) * self.n[1] > 0 else -1

    @property
    def clearance(self) -> float:
        """How far the tube reaches from the line through its ends: its radius, when straight."""
        return self.r

    def center_items(self) -> list:
        """The center line, as a drawing item."""
        return [Line(self.a, self.b, "center")]


class _Curved(_Body):
    """A bent tube in a view: its center line, projected, as samples (distance along the
    tube from `a`, point, unit tangent) a degree of turn apart at most, and a sample at every
    bend of the profile. Its edges are the center line offset by the radius there along the
    normal (a tube's silhouette is exactly that: a bent tube is the envelope of spheres on
    its center line), as polylines through the same samples. Distances are developed (true)
    lengths, so a profile of a bent tube is in developed distance; `length` is the developed
    length. A projected arc is not a circle unless its plane faces the view, so arcs are
    always sampled, never drawn as Arc primitives."""

    curved = True

    def __init__(self, samples: list[tuple[float, Point, Point]], r: float,
                 profile: list[tuple[float, float]] | None = None):
        super().__init__(samples[0][1], samples[-1][1], r, profile)
        self.samples = samples
        self.length = samples[-1][0]

    @classmethod
    def of(cls, path, project, r: float, profile, reverse: bool = False,
           origin: Point = (0.0, 0.0)) -> "_Curved":
        """The samples of `path` (from the tube's dropout node) seen through `project`
        (a linear map of a 3D point or direction to 2D, then moved by -`origin`); drawn from
        the dropout end when `reverse`, else from the far end, where a tube's `start` is."""
        length = path.length
        marks = {s for s, _ in polyline(path)}
        marks |= {length - d for d, _ in (profile or ()) if 0 < d < length}
        marks = sorted(marks)
        keep = [marks[0]]
        for s in marks[1:]:
            if s - keep[-1] > 1e-9:
                keep.append(s)
            else:
                keep[-1] = s if s == length else keep[-1]
        samples = []
        for s in keep:
            t = project(path.tangent_at(s))
            norm = math.hypot(*t)
            if norm < 1e-9 and samples and s == keep[-1]:  # the tube turns back: the limit
                tangent = samples[-1][2]
            elif norm < 1e-9:
                raise ValueError("a bent tube seen end-on cannot be drawn in this view")
            else:
                tangent = (t[0] / norm, t[1] / norm)
            x, y = project(path.point_at(s))
            samples.append((s, (x - origin[0], y - origin[1]), tangent))
        if reverse:
            return cls(samples, r, profile)
        return cls([(length - s, p, (-t[0], -t[1])) for s, p, t in reversed(samples)], r,
                   profile)

    def reversed(self) -> "_Curved":
        """The same tube drawn from its other end."""
        length = self.length
        profile = None if not self.profile else [(length - d, r) for d, r in
                                                 reversed(self.profile)]
        return _Curved([(length - d, p, (-t[0], -t[1])) for d, p, t in reversed(self.samples)],
                       self.r, profile)

    def _edge(self, i: int, side: int) -> Point:
        d, (x, y), (tx, ty) = self.samples[i]
        off = side * self.r_at(d)
        return (x - off * ty, y + off * tx)

    def edge(self, side: int) -> tuple[Point, Point]:
        return self._edge(0, side), self._edge(len(self.samples) - 1, side)

    def edge_points(self, side: int, t0: float | None = None,
                    t1: float | None = None) -> list[tuple[float, Point]]:
        t0, t1 = 0.0 if t0 is None else t0, self.length if t1 is None else t1
        full = [(d, self._edge(i, side)) for i, (d, _, _) in enumerate(self.samples)]
        return ([(t0, _along(full, t0))]
                + [(d, p) for d, p in full if t0 + 1e-9 < d < t1 - 1e-9]
                + [(t1, _along(full, t1))])

    def center_points(self, t0: float | None = None, t1: float | None = None) -> list[Point]:
        """The center line from distance t0 (default 0) to t1 (default the length)."""
        t0, t1 = 0.0 if t0 is None else t0, self.length if t1 is None else t1
        full = [(d, p) for d, p, _ in self.samples]
        return ([_along(full, t0)] + [p for d, p in full if t0 + 1e-9 < d < t1 - 1e-9]
                + [_along(full, t1)])

    def distance_at(self, run: float) -> float:
        """The distance along the tube where its drawn center line has run `run` (or all of
        it, if shorter) from `a`."""
        total = 0.0
        for (d0, p, _), (d1, q, _) in zip(self.samples, self.samples[1:]):
            step = math.dist(p, q)
            if total + step >= run:
                return d0 + (d1 - d0) * (run - total) / step
            total += step
        return self.length

    @property
    def clearance(self) -> float:
        """The farthest the outline reaches from the line through the ends (at least r)."""
        reach = self.r
        for side in (1, -1):
            for _, p in self.edge_points(side):
                reach = max(reach, abs((p[0] - self.a[0]) * self.n[0]
                                       + (p[1] - self.a[1]) * self.n[1]))
        return reach

    def center_items(self) -> list:
        return [Polyline([p for _, p, _ in self.samples], "center")]


def _along(points: list[tuple[float, Point]], d: float) -> Point:
    """The point at distance d on the polyline of (distance, point) pairs."""
    for (d0, p), (d1, q) in zip(points, points[1:]):
        if d <= d1:
            k = 0.0 if d1 == d0 else (d - d0) / (d1 - d0)
            return (p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k)
    return points[-1][1]


def _tube_body(frame: Frame, tube, a: Point, b: Point, f0: float = 0.0,
               f1: float = 1.0, axes: tuple[int, int] = (0, 2), curved: bool = True,
               project=None, origin: Point = (0.0, 0.0)) -> _Body:
    """The tube drawn from a to b, its projection of the part f0..f1 of the tube (the
    fractions of sabcad.tapers.outline_profile), with its profile when it tapers. A bent tube
    (when `curved`) is drawn along its center line seen along the axis not in `axes` (0, 2:
    the side, 0, 1: the plan), from a (its far node) to b (its dropout node); else, or when
    not `curved`, along the line from a to b, with its profile along its developed length.
    Given `project` (a linear map of a 3D point or direction to 2D, moved by -`origin`), it
    replaces `axes`: the bent or wrapped tube is drawn through it, a wrap whole."""
    from sabcad.tapers import outline_profile
    if tube.wrap_radius and curved:
        return _wrap_body(frame, tube, axes, project, origin)
    profile = outline_profile(frame, tube, f0, f1)
    if tube.bends and curved:
        path = path_of(frame.nodes, tube)
        scaled = None if profile is None else [(f * path.length, od / 2) for f, od in profile]
        return _Curved.of(path, project or (lambda v: (v[axes[0]], v[axes[1]])), tube.od / 2,
                          scaled, origin=origin)
    length = math.dist(a, b)
    return _Body(a, b, tube.od / 2,
                 None if profile is None else [(f * length, od / 2) for f, od in profile])


def _wrap_body(frame: Frame, tube, axes: tuple[int, int], project=None,
               origin: Point = (0.0, 0.0)) -> _Curved:
    """A wrap-around seat stay (sabcad.wrap) seen along the axis not in `axes`: in the side
    view (0, 2) its first half, the stay, the join and half the ring (`wrap.half_path`), from
    the tube's far end, the ring's front, to its dropout node; the other half, mirrored, lies
    over it. In the plan (0, 1) the whole tube, the two halves being apart there. The profile
    is the tube's: the taper at each dropout end, and the large diameter between. Seen
    through `project` (see _tube_body), the whole tube."""
    from sabcad.tapers import radii_along
    whole = project is not None or axes == (0, 1)
    path = path_of(frame.nodes, tube) if whole else half_path(frame.nodes, tube)
    profile = radii_along(frame, tube, 0.0, path.length)
    return _Curved.of(path, project or (lambda v: (v[axes[0]], v[axes[1]])), tube.od / 2,
                      profile, origin=origin)


def stay_body(frame: Frame, tube, rear: Point, other: Point, curved: bool = True) -> _Body:
    """The stay (or fork blade) drawn from its dropout end `rear` to its other end `other`, with its
    profile (the tubes run from the other end to the dropout end). A bent stay is drawn along
    its center line in the side plane (from its dropout node), unless not `curved`: then
    straight, as long as it is, `rear` to `other`."""
    body = _tube_body(frame, tube, other, rear, curved=curved)
    if body.curved:
        return body.reversed()
    if body.profile is None:
        return _Body(rear, other, tube.od / 2)
    length = body.length
    return _Body(rear, other, tube.od / 2,
                 [(length - d, r) for d, r in reversed(body.profile)])


def bent_covers(frame: Frame, tube: str, *, start: str) -> list[list[Point]]:
    """The convex counter-clockwise pieces that cover a bent stay's side-plane band, from
    `start` ("tang": the tube's end, or "node": the dropout node) to its far node: a
    quadrilateral between each two samples of its center line, as wide as the tube there.
    Each runs SEAM_OVERLAP past its ends along its edges, so that a segment lying across
    where two meet is inside one of them (as sabcad.dropouts.band_pieces does)."""
    t = next(t for t in frame.tubes if t.name == tube)
    if start not in ("tang", "node"):
        raise ValueError(f"Unknown band start {start!r}.")
    body = stay_body(frame, t, None, None)
    begin = tang_length(frame, tube) if start == "tang" else 0.0
    right, left = (body.edge_points(side, begin, body.length) for side in (-1, 1))
    pieces = []
    for (_, r0), (_, r1), (_, l0), (_, l1) in zip(right, right[1:], left, left[1:]):
        if math.dist(r0, r1) < 1e-9 or math.dist(l0, l1) < 1e-9:
            continue
        k = SEAM_OVERLAP
        pieces.append([_toward(r0, r1, k), _toward(r1, r0, k),
                       _toward(l1, l0, k), _toward(l0, l1, k)])
    return pieces


def dropout_items(frame: Frame, end: str, style: str, *, old: float, thickness: float) -> list:
    """The drive-side (right) dropout at `end` ("rear" or "front") in the side plane, as an
    outline: its plate's segments and eye, hidden where the right stays' or blade's band covers
    them, as the stay is nearer the viewer (PRD FR-18, FR-19). The bands start at the tang, or at
    the node for `plate`. Page 3's dropout view and the side view draw the same lines. A
    `cut_to_fit` end has no dropout to draw: callers do not ask."""
    segments, holes = drawn_outline(frame, end, style, old=old, thickness=thickness)
    start = "tang" if has_tang(style) else "node"
    covers: list = []
    for key in TANG_TUBES[end]:
        name = f"{key}_r"
        t = next(t for t in frame.tubes if t.name == name)
        covers += (bent_covers(frame, name, start=start) if t.bends or t.wrap_radius
                   else band_pieces(tube_band(frame, name, start=start)))
    return ([Line(a, b, "outline") for a, b in hidden_by(segments, covers)]
            + [Circle(hole.center, hole.r, "outline") for hole in holes])


def end_stop(frame: Frame, tube: str, style: str, body: _Body) -> float:
    """Where the outline of the stay or blade `tube`, drawn as `body` from its far end to its
    dropout node, stops: the distance from the far end along `body`, its length less the tang
    distance (none for `plate`, which stops at the node). A bent tube's distances are developed
    ones, the tang's own; a straight tube's follow its drawn length, in proportion."""
    t = next(t for t in frame.tubes if t.name == tube)
    cut = end_length(frame, tube, style)
    if not body.curved:
        cut *= body.length / math.dist(frame.nodes[t.start], frame.nodes[t.end])
    return body.length - cut


def _wrap_cap(body: _Curved) -> Polyline:
    """The front of a wrap's ring seen from the side, where the tube turns back: its end-on
    section, a half circle of the tube's radius round the end of the center line, on the side
    away from the rest of the tube."""
    (_, tip, (tx, ty)) = body.samples[0]  # the far end's tangent points back into the tube
    bulge = math.degrees(math.atan2(-ty, -tx))
    return Polyline(arc_points(tip, body.r_at(0.0), bulge - 90.0, bulge + 90.0), "outline")


def _inside_polygon(p: Point, polygon: list[Point]) -> bool:
    """Whether p is inside the polygon (even-odd rule)."""
    inside = False
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y0 > p[1]) != (y1 > p[1]) and p[0] < x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def _hide_behind(lines: list, polygon: list[Point]) -> list:
    """The straight `lines` less the parts inside `polygon`, a nearer tube's silhouette that
    hides them: each line is cut where it crosses the polygon's edges, and the pieces whose
    middle is inside are dropped."""
    kept = []
    for line in lines:
        if not isinstance(line, Line):
            kept.append(line)
            continue
        cuts = {0.0, 1.0}
        for c, d in zip(polygon, polygon[1:] + polygon[:1]):
            s = _crossing(line.a, line.b, c, d)
            if s is not None and _on_segment(line.a, line.b, s, c, d):
                cuts.add(s)
        ordered = sorted(cuts)
        for s0, s1 in zip(ordered, ordered[1:]):
            if s1 - s0 < 1e-9:
                continue
            a = (line.a[0] + s0 * (line.b[0] - line.a[0]), line.a[1] + s0 * (line.b[1] - line.a[1]))
            b = (line.a[0] + s1 * (line.b[0] - line.a[0]), line.a[1] + s1 * (line.b[1] - line.a[1]))
            if not _inside_polygon(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), polygon):
                kept.append(Line(a, b, line.style))
    return kept


def _wrap_silhouette(body: _Curved) -> list[Point]:
    """The outline of a wrap's half seen from the side as one closed polygon: down one edge,
    round the front's cap, and back up the other."""
    left = [p for _, p in body.edge_points(1)]
    right = [p for _, p in body.edge_points(-1)]
    cap = list(_wrap_cap(body).points)  # from one edge's first point round to the other's
    if math.dist(cap[0], left[0]) < math.dist(cap[0], right[0]):
        cap.reverse()
    return left + right[::-1] + cap


def _t_on_body_edge(p0: Point, u: Point, receiver: _Body, toward: Point) -> float | None:
    """Parameter t on p0 + t u where it meets the receiver's edge facing `toward`."""
    side = receiver.side_of(toward)
    q, _ = receiver.edge(side)
    denom = u[0] * receiver.n[0] + u[1] * receiver.n[1]
    if abs(denom) < 1e-9:
        return None
    return ((q[0] - p0[0]) * receiver.n[0] + (q[1] - p0[1]) * receiver.n[1]) / denom


def _t_leaving_circle(p0: Point, u: Point, center: Point, r: float) -> float | None:
    """Largest t where p0 + t u crosses the circle (leaving it)."""
    w = (center[0] - p0[0], center[1] - p0[1])
    along = w[0] * u[0] + w[1] * u[1]
    perp2 = w[0] ** 2 + w[1] ** 2 - along ** 2
    if perp2 >= r * r:
        return None
    return along + math.sqrt(r * r - perp2)


def _trim(body: _Body, side: int, start, end,
          stops: tuple[float | None, float | None] = (None, None)) -> tuple[Point, Point]:
    """One edge of `body`, trimmed at the start/end receivers (None, _Body or circle), and cut
    at `stops`, the distances along the center line where it begins and ends (None: no cut)."""
    p0, p1 = body.edge(side)
    u, length = body.u, body.length
    t0, t1 = 0.0, length

    def hit(receiver, toward):
        if receiver is None:
            return None
        if isinstance(receiver, _Body):
            return _t_on_body_edge(p0, u, receiver, toward)
        center, r = receiver
        return _t_leaving_circle(p0, u, center, r)

    t = hit(start, body.b)
    if t is not None and 0 <= t < length:
        t0 = t
    if isinstance(end, _Body):
        t = hit(end, body.a)
        if t is not None and t0 < t <= length:
            t1 = t
    t0, t1 = _stopped(t0, t1, stops)
    return ((p0[0] + t0 * u[0], p0[1] + t0 * u[1]), (p0[0] + t1 * u[0], p0[1] + t1 * u[1]))


def _stopped(t0: float, t1: float, stops: tuple[float | None, float | None]):
    """The distances t0, t1 cut to `stops` (None: not cut)."""
    return (t0 if stops[0] is None else max(t0, stops[0]),
            t1 if stops[1] is None else min(t1, stops[1]))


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


def _circle_ts(p: Point, q: Point, center: Point, r: float) -> list[float]:
    """The fractions of the segment p -> q where it crosses the circle."""
    dx, dy = q[0] - p[0], q[1] - p[1]
    wx, wy = p[0] - center[0], p[1] - center[1]
    a, b, c = dx * dx + dy * dy, 2 * (wx * dx + wy * dy), wx * wx + wy * wy - r * r
    disc = b * b - 4 * a * c
    if a == 0 or disc < 0:
        return []
    roots = [(-b - math.sqrt(disc)) / (2 * a), (-b + math.sqrt(disc)) / (2 * a)]
    return [s for s in roots if 0 <= s <= 1]


def _trim_edge(body: _Body, side: int, start, end,
               stops: tuple[float | None, float | None] = (None, None)) -> list[Point]:
    """One edge of a tapered `body` (or one meeting a tapered receiver) as a polyline,
    trimmed at the start and end receivers (None, _Body or circle). The same rules as
    `_trim`, along the profile: the start receiver trims at the edge's first meeting with
    its facing edge, the end receiver at its first meeting after that, a circle at the
    last place the edge leaves it. Then it is cut at `stops` (see `_trim`)."""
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
    t0, t1 = _stopped(t0, t1, stops)
    return [p for _, p in body.edge_points(side, t0, t1)]


def _on_segment(p: Point, q: Point, s: float, c: Point, d: Point) -> bool:
    """Whether the point at fraction s of p -> q is within the segment c -> d."""
    x, y = p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1])
    fx, fy = d[0] - c[0], d[1] - c[1]
    k = ((x - c[0]) * fx + (y - c[1]) * fy) / (fx * fx + fy * fy)
    return -1e-9 <= k <= 1 + 1e-9


def _tapered(*bodies) -> bool:
    """Whether an outline needs polylines along the profile: a tapered or bent tube."""
    return any(isinstance(b, _Body) and (b.profile or b.curved) for b in bodies)


def _outline(body: _Body, start=None, end=None, caps: tuple[bool, bool] = (False, False),
             stops: tuple[float | None, float | None] = (None, None)):
    """Both edges (trimmed) and the requested square end caps. A tapered tube's edges are
    polylines along its profile, with no zero-length segment. An end with a stop (a distance
    along the center line, where a stay or blade ends at its dropout) ends square there, with
    its cap."""
    caps = (caps[0] or stops[0] is not None, caps[1] or stops[1] is not None)
    if not _tapered(body, start, end):
        left = _trim(body, 1, start, end, stops)
        right = _trim(body, -1, start, end, stops)
        items = [Line(*left, "outline"), Line(*right, "outline")]
        ends = [(left[0], right[0]), (left[1], right[1])]
    else:
        left, right = (_trim_edge(body, s, start, end, stops) for s in (1, -1))
        items = [Line(p, q, "outline") for edge in (left, right)
                 for p, q in zip(edge, edge[1:]) if math.dist(p, q) > 1e-9]
        ends = [(left[0], right[0]), (left[-1], right[-1])]
    items += [Line(*ends[i], "outline") for i in (0, 1) if caps[i]]
    return items


def _crown_outline(frame: Frame, race: Point, axis_up: Point) -> Polyline:
    """The fork crown (PRD 6.3) seen from the side: a rectangle CROWN_HEIGHT along the steering
    axis down from the crown race, and the wider of the blades' socket width W and the steerer's OD
    at its crown end plus twice CROWN_WALL across it, centered on the axis."""
    _, socket, steerer = crown_ods(frame)
    half = (max(socket, steerer) + 2 * CROWN_WALL) / 2
    across = (axis_up[1], -axis_up[0])
    top = [(race[0] + s * half * across[0], race[1] + s * half * across[1]) for s in (-1, 1)]
    bottom = [(x - CROWN_HEIGHT * axis_up[0], y - CROWN_HEIGHT * axis_up[1])
              for x, y in reversed(top)]
    return Polyline(top + bottom, "outline", closed=True)


def _deg_from_back(p_from: Point, p_to: Point) -> float:
    """Angle above horizontal of the line p_from -> p_to that rises to the rear."""
    return math.degrees(math.atan2(p_to[1] - p_from[1], -(p_to[0] - p_from[0])))


def side_view(frame: Frame, bb_shell_od: float | None = None,
              text_size: float = TEXT_SIZE, tire: dict | None = None,
              dropouts: dict | None = None) -> View:
    """The side elevation of `frame`: geometry, axle marks and FR-18 dimensions, with the
    labels laid out for `text_size` (mm, in the drawing's own units).

    The Frame carries no BB shell; given `bb_shell_od`, the shell is drawn as a circle and
    the seat tube, down tube and chainstay outlines end on it, else they run to the BB.
    Given the design's values as `dropouts` (rear_dropout, front_dropout, rear_old, front_old,
    dropout_thickness), the drive-side dropouts are drawn (OutlineDropoutRear and
    OutlineDropoutFront), and each stay and blade ends square at its tang, or at the node for a
    `plate` (PRD FR-18); else they run to the axle, as before.
    Given the design's values as `tire`, the rear tire's two arcs are drawn in the rear triangle
    (sabcad.tire.tire_side), broken behind the labels as they are printed (tire_arcs). The
    screen's tab does not use this: it breaks the arcs as the screen enlarges the labels
    (sabcad.drawing.compose.tab_views).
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
    wrapped = bool(tubes["seat_stay_l"].wrap_radius)  # one tube, drawn to the ring's front
    style = {"chainstay_l": "rear_dropout", "seat_stay_l": "rear_dropout",
             "fork_blade_l": "front_dropout"}

    def stops(name: str, b: _Body) -> tuple[float | None, float | None]:
        """Where `b`'s outline stops at its dropout; none without the design's `dropouts`."""
        if dropouts is None:
            return (None, None)
        return (None, end_stop(frame, name, dropouts[style[name]], b))

    items: list = []
    # Center lines (FR-18, FR-22): full node-to-node lengths.
    for name, b in (("top_tube", tt), ("down_tube", dt), ("seat_tube", st), ("head_tube", ht),
                    ("chainstay_l", cs), ("seat_stay_l", ss), ("fork_blade_l", fb)):
        items.append(Marked("Center" + _tag(name), b.center_items()))

    # Steering axis: rake foot point -> crown race -> head tube bottom; head tube top ->
    # steerer top. The head tube's own center line fills the gap (no overlapping dashes).
    axis_up = _unit_between(n["crown_race"], n["head_tube_top"])
    fwd = (axis_up[1], -axis_up[0])  # perpendicular, pointing forward
    fa = n["front_axle"]
    rake = (fa[0] - n["crown_race"][0]) * fwd[0] + (fa[1] - n["crown_race"][1]) * fwd[1]
    foot = (fa[0] - rake * fwd[0], fa[1] - rake * fwd[1])
    lower = [foot, n["crown_race"]] + ([n["head_tube_bottom"]]
                                       if n["head_tube_bottom"] != n["crown_race"] else [])
    axis = [Polyline(lower, "center")]
    if n["steerer_top"] != n["head_tube_top"]:
        axis.append(Line(n["head_tube_top"], n["steerer_top"], "center"))
    items.append(Marked("SteeringAxis", axis))

    # Outlines (FR-18): edges at +-OD/2, trimmed at the joint they butt against.
    items += [
        Marked("OutlineHeadTube", _outline(ht, caps=(True, True))),
        Marked("OutlineSeatTube", _behind_wrap(_outline(st, start=shell, caps=(False, True)),
                                               ss if wrapped else None)),
        Marked("OutlineTopTube", _outline(tt, start=st, end=ht)),
        Marked("OutlineDownTube", _outline(dt, start=shell, end=ht)),
        Marked("OutlineChainstay", _outline(cs, start=shell, stops=stops("chainstay_l", cs))),
        Marked("OutlineSeatStay", _outline(ss, stops=stops("seat_stay_l", ss)) + [_wrap_cap(ss)]
               if wrapped else _outline(ss, start=stay_on, stops=stops("seat_stay_l", ss))),
        Marked("OutlineForkBlade", _outline(fb, caps=(True, False),
                                            stops=stops("fork_blade_l", fb))),
    ]
    items.append(Marked("OutlineCrown", [_crown_outline(frame, n["crown_race"], axis_up)]))
    if shell:
        items.append(Marked("OutlineBbShell", [Circle(*shell, "outline")]))
    steerer = tubes["steerer"]
    if n["steerer_top"] != n["head_tube_top"]:
        visible = _tube_body(frame, steerer, n["head_tube_top"], n["steerer_top"],
                             math.dist(frame.nodes[steerer.start],
                                       frame.nodes["head_tube_top"])
                             / math.dist(frame.nodes[steerer.start], frame.nodes[steerer.end]))
        items.append(Marked("OutlineSteerer", _outline(visible, caps=(False, True))))

    if dropouts is not None:
        for end, tag in (("rear", "Rear"), ("front", "Front")):
            if dropouts[f"{end}_dropout"] == CUT_TO_FIT:  # nothing to draw: no group at all
                continue
            items.append(Marked(f"OutlineDropout{tag}", dropout_items(
                frame, end, dropouts[f"{end}_dropout"], old=dropouts[f"{end}_old"],
                thickness=dropouts["dropout_thickness"])))

    items.append(Marked("AxleRear", axle_mark(n["rear_axle"])))
    items.append(Marked("AxleFront", axle_mark(fa)))

    radius = {"seat_tube": st.r, "head_tube": ht.r, "fork": fb.clearance,
              "chainstay": cs.clearance}
    items += _dimensions(items, n, num, foot, rake, fwd, radius, text_size, wrapped)
    drawn = break_dim_lines(items)
    if tire is None:
        return View("side", drawn)
    # The tire is a reference: added last, so it moves no dimension and breaks no dimension line.
    return View("side", drawn + [tire_arcs(frame, tire, [t for i in drawn for t in _texts(i)])])


def tire_arcs(frame: Frame, tire: dict, labels: list[Text], floor: float = 0.0) -> Marked:
    """The tire's arcs (the design's values `tire`) broken behind every one of `labels`, as a
    dimension line is (FR-18), each label taken at its size or `floor` if that is larger: the
    size a label is shown at on screen, where it is at least 9 px (FR-28, FR-18a). The group is
    tagged RefTire."""
    shown = [replace(t, size=max(t.size, floor)) for t in labels]
    return Marked("RefTire", [piece for arc in tire_side(frame, tire)
                              for piece in break_arc(arc, shown)])


def _behind_wrap(lines: list, wrap: _Curved | None) -> list:
    """The seat tube's outline, less what a wrap-around seat stay's ring hides: the stay is
    nearer the viewer than the seat tube."""
    return lines if wrap is None else _hide_behind(lines, _wrap_silhouette(wrap))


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
                radius: dict, size: float, wrapped: bool = False) -> list:
    """FR-18 dimensions and angles, labeled in text of `size`; `radius` holds the radii
    of the tubes whose dimension labels sit beside them. Local ones first; stack, reach and
    wheelbase then go outside the bounding box of everything drawn so far. The top tube's goes
    clear of a wrap-around seat stay's ring too (`wrapped`), which may stand above the top tube."""
    bb, ra, fa = n["bb"], n["rear_axle"], n["front_axle"]
    crown, top = n["crown_race"], n["head_tube_top"]
    sta = _deg_from_back(bb, n["seat_tube_top"])
    hta = _deg_from_back(crown, top)

    # The TT dimension goes above the top tube, clear of everything at its two ends.
    ends = [p for item in geometry if isinstance(item, Marked)
            and item.tag in ("OutlineSeatTube", "OutlineHeadTube", "OutlineSteerer",
                             *(("OutlineSeatStay",) if wrapped else ()))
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
