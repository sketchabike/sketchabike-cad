# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The along-the-stay views (PRD FR-19a): each stay pair drawn square onto its own plane, beside
the side view. Expected values are worked from the frame's nodes with the plane's definition
(along = (P - A) . d, across = P_y), never read back from the drawing code; the clearance is
checked by brute force over every pair of segments.
"""

import math
import re

import pdf_tools
import pytest
from fit import CASES as FIT_CASES
from fit import frame_of, texts
from data.reference_frames import HW1
from test_side_page import CASES as SIDE_CASES
from straight import straight_defaults
from test_strip_label import clearance

from sabcad.curves import path_of
from sabcad.drawing.along import ALONG_CLEAR, ALONG_STEP, chainstay_along, seat_stay_along
from sabcad.drawing.primitives import (Arc, Circle, Line, Marked, Polyline, Text, View,
                                       arc_points, text_box)
from sabcad.drawing.rear import STACK_STEP
from sabcad.drawing.side import side_view
from sabcad.dropouts import PLATE_LENGTH, plate_mid
from sabcad.params import defaults
from sabcad.solve import solve
from sabcad.tapers import od_at_node
from sabcad.wrap import tube_wrap

ALL = {f"fit {k}": v for k, v in FIT_CASES.items()}
ALL.update({f"side {k}": {**defaults(), **v} for k, v in SIDE_CASES.items()})
# Straight stays: a design with no bends, so no station dimensions (FR-19a).
ALL["straight"] = straight_defaults()
# The seat stay offset's range ends (PRD 5.2), as far as a valid design reaches them: -300 and
# 2000 themselves are refused with the other inputs at their defaults, so the nearest valid
# offsets, each with the inputs that make room for it.
ALL["offset low"] = {**straight_defaults(), "seat_stay_offset": -290.0, "seat_tube_extension": 300.0}
ALL["offset high"] = {**straight_defaults(), "seat_stay_offset": 1950.0, "seat_tube_length": 2000.0,
                      "seat_tube_extension": 0.0, "top_tube_length": 2000.0}
ARGS = [pytest.param(name, pair, id=f"{name}|{pair}") for name in ALL
        for pair in ("seat_stay", "chainstay")]
_BUILT: dict = {}


def built(name):
    """(values, frame, side view, seat stay view, chainstay view), once per design."""
    if name not in _BUILT:
        values = ALL[name]
        frame = frame_of(values) if name.startswith(("fit", "offset")) else solve(values)
        side = side_view(frame, bb_shell_od=values["bb_shell_od"])
        seat = seat_stay_along(frame, side)
        chain = chainstay_along(frame, side, rear_old=values["rear_old"],
                                dropout_thickness=values["dropout_thickness"],
                                bb_shell_od=values["bb_shell_od"],
                                bb_shell_width=values["bb_shell_width"])
        _BUILT[name] = (values, frame, side, seat, chain)
    return _BUILT[name]


def marks(items, prefix):
    return {m.tag: m for m in items if isinstance(m, Marked) and m.tag.startswith(prefix)}


def center_points(m: Marked) -> list:
    out = []
    for it in m.items:
        out += [it.a, it.b] if isinstance(it, Line) else list(it.points)
    return out


class Plane:
    """The pair's plane, by hand: A the left dropout node, d the unit side-view direction to the
    far node (V for a wrap-around), n the unit normal on the view's side."""

    def __init__(self, frame, pair):
        left = next(t for t in frame.tubes if t.name == f"{pair}_l")
        self.wrap = bool(left.wrap_radius)
        self.left = left
        self.a = frame.nodes[left.end]
        self.far = tube_wrap(frame.nodes, left).corner if self.wrap else frame.nodes[left.start]
        run = math.hypot(self.far[0] - self.a[0], self.far[2] - self.a[2])
        self.d = ((self.far[0] - self.a[0]) / run, (self.far[2] - self.a[2]) / run)
        n = (-self.d[1], self.d[0])
        up = pair == "seat_stay"  # up and back; chainstays below
        self.n = n if (n[1] > 0) == up else (-n[0], -n[1])

    def along(self, p):
        return (p[0] - self.a[0]) * self.d[0] + (p[2] - self.a[2]) * self.d[1]

    def drawn(self, p, anchor, anchor3):
        """Where the model point p is drawn, given the drawn point `anchor` of the model point
        anchor3: the plane's map, relative."""
        k = (self.along(p) - self.along(anchor3))
        c = anchor3[1] - p[1]
        return (anchor[0] + k * self.d[0] + c * self.n[0],
                anchor[1] + k * self.d[1] + c * self.n[1])


def ends(view, pair, plane):
    """(left dropout end, right dropout end, left far end, right far end) of the drawn stays. A
    wrap-around is one center line from dropout to dropout; its far ends are the join corners V,
    which the path rounds off, so they are placed from the drawn dropouts by the plane's map."""
    if plane.wrap:
        pts = center_points(marks(view.items, "Center")["CenterSeatStayAlongWrap"])
        dl, dr = pts[-1], pts[0]  # drawn from the far end, as the side view draws it: right first
        mirror = lambda p: (p[0], -p[1], p[2])  # noqa: E731
        return (dl, dr, plane.drawn(plane.far, dl, plane.a),
                plane.drawn(mirror(plane.far), dr, mirror(plane.a)))
    tag = "SeatStay" if pair == "seat_stay" else "Chainstay"
    left = center_points(marks(view.items, "Center")[f"Center{tag}AlongL"])
    right = center_points(marks(view.items, "Center")[f"Center{tag}AlongR"])
    return left[-1], right[-1], left[0], right[0]


def pick(name, pair):
    values, frame, side, seat, chain = built(name)
    return values, frame, side, (seat if pair == "seat_stay" else chain), Plane(frame, pair)


@pytest.mark.parametrize("name,pair", ARGS)
def test_axis_parallel_to_side_stay_line(name, pair):
    """FR-19a: the view's axis, through the midpoints of the dropout ends and of the far ends,
    is parallel to the side-view stay line."""
    _, frame, side, view, plane = pick(name, pair)
    dl, dr, fl, fr = ends(view, pair, plane)
    mid0 = ((dl[0] + dr[0]) / 2, (dl[1] + dr[1]) / 2)
    mid1 = ((fl[0] + fr[0]) / 2, (fl[1] + fr[1]) / 2)
    run = math.dist(mid0, mid1)
    cross = ((mid1[0] - mid0[0]) * plane.d[1] - (mid1[1] - mid0[1]) * plane.d[0]) / run
    assert abs(math.asin(max(-1.0, min(1.0, cross)))) < 1e-9
    assert (mid1[0] - mid0[0]) * plane.d[0] + (mid1[1] - mid0[1]) * plane.d[1] > 0


@pytest.mark.parametrize("name,pair", ARGS)
def test_drawn_chord_is_true(name, pair):
    """FR-19a: in its plane a stay's chord is true: the drawn center line's dropout end to far
    end equals the 3D chord (dropout node to far node, V for a wrap-around), for both stays."""
    _, frame, side, view, plane = pick(name, pair)
    dl, dr, fl, fr = ends(view, pair, plane)
    chord = math.dist(plane.a, plane.far)
    assert math.dist(dl, fl) == pytest.approx(chord, abs=0.01)
    assert math.dist(dr, fr) == pytest.approx(chord, abs=0.01)


@pytest.mark.parametrize("name,pair", ARGS)
def test_spacings_true(name, pair):
    """FR-19a: the drawn distance between the two dropout ends is the stays' spacing there
    (twice the node's y), and between the far ends is the spacing at the far end
    (ss_spacing_top, cs_spacing_bb; for a wrap-around, between the join corners)."""
    _, frame, side, view, plane = pick(name, pair)
    dl, dr, fl, fr = ends(view, pair, plane)
    assert math.dist(dl, dr) == pytest.approx(2 * plane.a[1], abs=0.01)
    far_spacing = frame.numbers["ss_spacing_top" if pair == "seat_stay" else "cs_spacing_bb"]
    assert math.dist(fl, fr) == pytest.approx(far_spacing, abs=0.01)


@pytest.mark.parametrize("name,pair", ARGS)
def test_left_stay_nearer_the_side_view(name, pair):
    """FR-19a: the rider's left stay (+y) is drawn nearer the side view (its offset along the
    view's normal from the side-view stay line is smaller), and the view lies on n's side."""
    _, frame, side, view, plane = pick(name, pair)
    dl, dr, fl, fr = ends(view, pair, plane)
    axle = (plane.a[0], plane.a[2])

    def offset(p):
        return (p[0] - axle[0]) * plane.n[0] + (p[1] - axle[1]) * plane.n[1]

    assert offset(dl) < offset(dr)
    assert offset(dl) > 0


def _seg_dist(s, t):
    def point_seg(p, a, b):
        ex, ey = b[0] - a[0], b[1] - a[1]
        k = 0.0 if ex == ey == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * ex + (p[1] - a[1]) * ey)
                                                   / (ex * ex + ey * ey)))
        return math.hypot(p[0] - a[0] - k * ex, p[1] - a[1] - k * ey)

    def turn(o, u, w):
        return (u[0] - o[0]) * (w[1] - o[1]) - (u[1] - o[1]) * (w[0] - o[0])

    if turn(*s, t[0]) * turn(*s, t[1]) < 0 and turn(*t, s[0]) * turn(*t, s[1]) < 0:
        return 0.0
    return min(point_seg(s[0], *t), point_seg(s[1], *t), point_seg(t[0], *s),
               point_seg(t[1], *s))


def segments(items):
    out = []
    for it in items:
        if isinstance(it, Marked):
            out += segments(it.items)
        elif isinstance(it, Line):
            out.append((it.a, it.b))
        elif isinstance(it, Polyline):
            pts = list(it.points) + ([it.points[0]] if it.closed else [])
            out += list(zip(pts, pts[1:]))
        elif isinstance(it, Circle):
            pts = arc_points(it.center, it.r, 0, 360)
            out += list(zip(pts, pts[1:]))
        elif isinstance(it, Arc):
            pts = arc_points(it.center, it.r, it.start_deg, it.end_deg)
            out += list(zip(pts, pts[1:]))
        elif isinstance(it, Text):
            box = text_box(it)
            out += list(zip(box, box[1:] + box[:1]))
    return out


def min_gap(mine, theirs, shift=(0.0, 0.0)):
    """The least distance between the two sets of segments, mine moved by `shift`."""
    best = math.inf
    boxed = [((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])), (a, b))
             for a, b in theirs]
    for a, b in mine:
        s = ((a[0] + shift[0], a[1] + shift[1]), (b[0] + shift[0], b[1] + shift[1]))
        x0, y0 = min(s[0][0], s[1][0]) - best, min(s[0][1], s[1][1]) - best
        x1, y1 = max(s[0][0], s[1][0]) + best, max(s[0][1], s[1][1]) + best
        for (bx0, by0, bx1, by1), t in boxed:
            if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
                continue
            best = min(best, _seg_dist(s, t))
            x0, y0, x1, y1 = (min(s[0][0], s[1][0]) - best, min(s[0][1], s[1][1]) - best,
                              max(s[0][0], s[1][0]) + best, max(s[0][1], s[1][1]) + best)
    return best


@pytest.mark.parametrize("name,pair", ARGS)
def test_clear_of_the_side_view(name, pair):
    """FR-19a: every item of the view is at least ALONG_CLEAR (30.0) mm from every item of the
    side view (segment to segment), and the offset D is the smallest that achieves it: moved
    0.01 mm back toward the side view, some pair is closer."""
    _, frame, side, view, plane = pick(name, pair)
    assert ALONG_CLEAR == 30.0
    mine, theirs = segments(view.items), segments(side.items)
    assert min_gap(mine, theirs) >= ALONG_CLEAR - 1e-6
    back = (-0.01 * plane.n[0], -0.01 * plane.n[1])
    assert min_gap(mine, theirs, back) < ALONG_CLEAR


def test_tapered_outline_follows_profile():
    """FR-21: default stays taper. The edge-to-edge width at a stay's dropout end is its
    OD there (the taper's), and at the seat stay's far end the tube's own OD."""
    _, frame, side, seat, chain = built("fit defaults")
    for view, tag, pair in ((seat, "SeatStay", "seat_stay"), (chain, "Chainstay", "chainstay")):
        plane = Plane(frame, pair)
        tube = plane.left
        pts = [p for m in (marks(view.items, "Outline")[f"Outline{tag}AlongL"],)
               for p in center_points(m)]
        along = sorted(pts, key=lambda p: p[0] * plane.d[0] + p[1] * plane.d[1])
        assert math.dist(along[0], along[1]) == pytest.approx(
            od_at_node(frame, tube, tube.end), abs=0.01)
        if pair == "seat_stay":
            assert math.dist(along[-1], along[-2]) == pytest.approx(
                od_at_node(frame, tube, tube.start), abs=0.01)
    assert od_at_node(frame, plane.left, plane.left.end) < plane.left.od  # it does taper


def test_wrap_drawn_whole():
    """FR-19a: a wrap-around seat stay is one tube, drawn whole with its ring: one center line
    from the left dropout end to the right one, and no left or right stay of its own."""
    _, frame, side, seat, chain = built("fit B wraparound")
    assert set(marks(seat.items, "Center")) == {"CenterSeatStayAlongWrap"}
    assert set(marks(seat.items, "Outline")) == {"OutlineSeatStayAlongWrap"}
    plane = Plane(frame, "seat_stay")
    dl, dr, _, _ = ends(seat, "seat_stay", plane)
    assert math.dist(dl, dr) == pytest.approx(2 * plane.a[1], abs=0.01)
    pts = center_points(marks(seat.items, "Center")["CenterSeatStayAlongWrap"])
    # the ring lies beyond the join corners, away from the dropouts, in the view's axis
    ring_far = max((p[0] - dl[0]) * plane.d[0] + (p[1] - dl[1]) * plane.d[1] for p in pts)
    assert ring_far > math.dist(plane.a, plane.far) * 0.9


def test_chainstay_view_has_shell_and_plates():
    """FR-19: the chainstay view draws both chainstays, the BB shell (bb_shell_width along y by
    bb_shell_od), and the two dropout plates (PLATE_LENGTH by dropout_thickness, centered
    plate_mid either side of the plane); no seat stays."""
    values, frame, side, seat, chain = built("straight")
    tags = {i.tag for i in chain.items if not i.tag.startswith("Dim")}
    assert {i.tag for i in chain.items if i.tag.startswith("Dim")} == {
        "DimChainstayAlongLength", "DimChainstayAlongSpacingDropout",
        "DimChainstayAlongSpacingFar", "DimChainstayAlongOld"}
    assert tags == {"CenterChainstayAlongL", "CenterChainstayAlongR", "OutlineChainstayAlongL",
                    "OutlineChainstayAlongR", "OutlineChainstayAlongBbShell",
                    "OutlineChainstayAlongDropoutL", "OutlineChainstayAlongDropoutR"}
    assert not any("SeatStay" in i.tag for i in chain.items)
    plane = Plane(frame, "chainstay")
    (shell,) = marks(chain.items, "OutlineChainstayAlongBbShell")[
        "OutlineChainstayAlongBbShell"].items
    p = shell.points
    sides = sorted(math.dist(p[i], p[(i + 1) % 4]) for i in range(4))
    assert sides == pytest.approx(sorted([values["bb_shell_od"]] * 2
                                         + [values["bb_shell_width"]] * 2), abs=1e-9)
    along = [(q[0] - p[0][0]) * plane.d[0] + (q[1] - p[0][1]) * plane.d[1] for q in p]
    assert max(along) - min(along) == pytest.approx(values["bb_shell_od"], abs=1e-9)
    centers = []
    for side_tag in "LR":
        (plate,) = marks(chain.items, f"OutlineChainstayAlongDropout{side_tag}")[
            f"OutlineChainstayAlongDropout{side_tag}"].items
        q = plate.points
        assert sorted(math.dist(q[i], q[(i + 1) % 4]) for i in range(4)) == pytest.approx(
            sorted([PLATE_LENGTH] * 2 + [values["dropout_thickness"]] * 2), abs=1e-9)
        centers.append(((q[0][0] + q[2][0]) / 2, (q[0][1] + q[2][1]) / 2))
    assert math.dist(*centers) == pytest.approx(
        2 * plate_mid(values["rear_old"], values["dropout_thickness"]), abs=1e-9)


@pytest.mark.parametrize("name,pair", [("fit B", "seat_stay"), ("fit B", "chainstay"),
                                       ("fit B hellenic", "seat_stay"),
                                       ("fit BENT", "seat_stay"), ("fit BENT", "chainstay"),
                                       ("fit B wraparound", "seat_stay"),
                                       ("fit wrap", "seat_stay")])
def test_bent_stay_is_its_projection(name, pair):
    """FR-19a: a bent (or wrapped) stay's drawn center line is its center line seen in the plane: every point of
    the drawn center line is the projection of a point of path_of(...): at (along, across)
    from the dropout end."""
    _, frame, side, view, plane = pick(name, pair)
    assert plane.left.bends or plane.wrap
    dl, dr, _, _ = ends(view, pair, plane)
    for tube, anchor, a3 in ((plane.left, dl, plane.a),
                             *(() if plane.wrap else
                               ((next(t for t in frame.tubes if t.name == f"{pair}_r"), dr,
                                 (plane.a[0], -plane.a[1], plane.a[2])),))):
        path = path_of(frame.nodes, tube)
        tag = "Wrap" if plane.wrap else tube.name[-1].upper()
        stem = "SeatStay" if pair == "seat_stay" else "Chainstay"
        drawn = center_points(marks(view.items, "Center")[f"Center{stem}Along{tag}"])

        def gap(s, p):
            want = plane.drawn(path.point_at(min(max(s, 0.0), path.length)), anchor, a3)
            return math.dist(want, p)

        for p in drawn:
            grid = [path.length * i / 400 for i in range(401)]
            best = min(grid, key=lambda s: gap(s, p))
            lo, hi = best - path.length / 400, best + path.length / 400
            for _ in range(40):  # ternary search for the nearest sample
                m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
                lo, hi = (lo, m2) if gap(m1, p) < gap(m2, p) else (m1, hi)
            assert gap((lo + hi) / 2, p) < 0.01


# --- the dimensions (FR-19a) ---------------------------------------------------------

TAG = {"seat_stay": "SeatStay", "chainstay": "Chainstay"}


def dims(view, pair, name):
    """The Marked groups `Dim<Stay>Along<name>` of the view (a regex for the name)."""
    return [m for m in view.items if isinstance(m, Marked)
            and re.fullmatch(f"Dim{TAG[pair]}Along{name}", m.tag)]


def one_dim(view, pair, name):
    (m,) = dims(view, pair, name)
    return m


def label_of(m):
    return next(i for i in m.items if isinstance(i, Text)).text


def lines_of(m):
    return [i for i in m.items if isinstance(i, Line)]


def line_along(m, direction):
    """The one line of the dimension parallel to `direction`: its dimension line."""
    out = [ln for ln in lines_of(m)
           if abs((ln.b[0] - ln.a[0]) * direction[1] - (ln.b[1] - ln.a[1]) * direction[0])
           < 1e-6 * math.dist(ln.a, ln.b)]
    assert len(out) == 1
    return out[0]


def span_of(m, direction):
    ln = line_along(m, direction)
    return math.dist(ln.a, ln.b)


def bends_of(plane):
    return [(i, b) for i, b in enumerate(plane.left.bends, 1) if b.offset != 0]


def far_chord(view, pair, plane):
    """The far (right) stay's drawn chord: (dropout end, unit direction to the far end)."""
    dl, dr, fl, fr = ends(view, pair, plane)
    run = math.dist(dr, fr)
    return dr, ((fr[0] - dr[0]) / run, (fr[1] - dr[1]) / run)


@pytest.mark.parametrize("name,pair", ARGS)
def test_length_label(name, pair):
    """FR-19a: bare mm_label(chord) for a straight stay, "Chord " + mm_label(chord) for a bent
    one; chord = 3D dropout node to far node (V for a wrap-around); the drawn dimension's span
    equals it within 0.01 mm."""
    _, frame, side, view, plane = pick(name, pair)
    chord = math.dist(plane.a, plane.far)
    want = f"{chord:.1f}mm"
    m = one_dim(view, pair, "Length")
    assert label_of(m) == ("Chord " + want if bends_of(plane) else want)
    _, u = far_chord(view, pair, plane)
    assert span_of(m, u) == pytest.approx(chord, abs=0.01)


@pytest.mark.parametrize("name,pair", ARGS)
def test_spacing_labels(name, pair):
    """FR-19a: the dropout spacing is mm_label(2 * y of the dropout node), the far spacing
    ss_spacing_top / cs_spacing_bb, both square to the axis, bare."""
    _, frame, side, view, plane = pick(name, pair)
    far = frame.numbers["ss_spacing_top" if pair == "seat_stay" else "cs_spacing_bb"]
    for tag, want in (("SpacingDropout", 2 * plane.a[1]), ("SpacingFar", far)):
        m = one_dim(view, pair, tag)
        assert label_of(m) == f"{want:.1f}mm"
        assert span_of(m, plane.n) == pytest.approx(want, abs=0.01)


@pytest.mark.parametrize("name,pair", ARGS)
def test_stations(name, pair):
    """FR-19a: one station per bend with offset != 0, label mm_label(bend.pos), its extension
    feet at the dropout node and pos (within 0.01) from it along the drawn chord; BENT's
    plane-90 seat stay bend included."""
    _, frame, side, view, plane = pick(name, pair)
    bends = bends_of(plane)
    assert len(dims(view, pair, r"Station\d+")) == len(bends)
    start, u = far_chord(view, pair, plane)
    for k, bend in bends:
        m = one_dim(view, pair, f"Station{k}")
        assert label_of(m) == f"{bend.pos:.1f}mm"
        feet = []
        for ln in lines_of(m):  # the extension lines: square to the chord
            if abs((ln.b[0] - ln.a[0]) * u[0] + (ln.b[1] - ln.a[1]) * u[1]) < 1e-6:
                foot = min((ln.a, ln.b), key=lambda p: abs((p[0] - start[0]) * -u[1]
                                                           + (p[1] - start[1]) * u[0]))
                feet.append((foot[0] - start[0]) * u[0] + (foot[1] - start[1]) * u[1])
        assert sorted(feet) == pytest.approx([0.0, bend.pos], abs=0.01)
        assert span_of(m, u) == pytest.approx(bend.pos, abs=0.01)


def test_old_on_chainstay_view():
    """FR-19: the chainstay view keeps today's plan's O.L.D. dimension: "O.L.D. 135.0mm" at the
    defaults, its span rear_old, across the axis; the seat stay view has none."""
    values, frame, side, seat, chain = built("fit defaults")
    plane = Plane(frame, "chainstay")
    m = one_dim(chain, "chainstay", "Old")
    assert label_of(m) == "O.L.D. 135.0mm"
    assert span_of(m, plane.n) == pytest.approx(values["rear_old"], abs=0.01)
    assert not dims(seat, "seat_stay", "Old")


@pytest.mark.parametrize("name,pair", ARGS)
def test_dimensions_on_far_side(name, pair):
    """FR-19a: every point of every dimension is farther from the side view (along n) than the
    near stay's dropout node, to a tick's reach; and the length and station rows' dimension
    lines are beyond all the view's geometry, across the chord."""
    _, frame, side, view, plane = pick(name, pair)
    dl, _, _, _ = ends(view, pair, plane)

    def level(p):
        return p[0] * plane.n[0] + p[1] * plane.n[1]

    dim_items = [m for m in view.items if m.tag.startswith("Dim")]
    geometry = [m for m in view.items if not m.tag.startswith("Dim")]
    assert dim_items
    for m in dim_items:
        for p in (q for s in segments([m]) for q in s):
            assert level(p) >= level(dl) - 1.5
    chord_dir = far_chord(view, pair, plane)[1]
    normal = (-chord_dir[1], chord_dir[0])
    if normal[0] * plane.n[0] + normal[1] * plane.n[1] < 0:
        normal = (-normal[0], -normal[1])
    edge = max((q[0] * normal[0] + q[1] * normal[1]) for s in segments(geometry) for q in s)
    rows = dims(view, pair, "Length") + dims(view, pair, r"Station\d+")
    for m in rows:
        line = line_along(m, chord_dir)
        for p in (line.a, line.b):
            assert p[0] * normal[0] + p[1] * normal[1] > edge


@pytest.mark.parametrize("name,pair", ARGS)
def test_labels_clear_in_print(name, pair):
    """FR-18: each along-view label is at least 0.5 mm from every line of its view, and no
    two labels overlap (true size)."""
    _, frame, side, view, plane = pick(name, pair)
    labels = [i for m in view.items for i in m.items if isinstance(i, Text)]
    assert labels
    lines = [s for m in view.items for it in m.items if not isinstance(it, Text)
             for s in segments([it])]
    boxes = [text_box(t) for t in labels]
    for t, box in zip(labels, boxes):
        for s in lines:
            assert clearance(box, s) >= 0.5, (t.text, s)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not pdf_tools.overlap(a, b)


def test_row_step_is_at_least_the_stack_step():
    """FR-19a: the stacked rows are no closer than the stacked dimensions of FR-18."""
    assert ALONG_STEP >= STACK_STEP


# The labels the along views carry for HW-1 (tests/data/reference_frames.py): O.L.D. 123, the
# stays' spacings at the dropouts 129, the chainstays' at the BB 48.0 and the seat stays' at the top
# 28.6, and each stay's length (the stays are straight).
ALONG_LABELS_HW1 = {
    "chainstay": ["O.L.D. 123.0mm", "129.0mm", "48.0mm", f"{HW1['chainstay_length_3d']:.1f}mm"],
    "seat_stay": ["129.0mm", "28.6mm", f"{HW1['seat_stay_length_3d']:.1f}mm"],
}


def test_hw1_labels():
    """FR-19, FR-19a, FR-18 label text: the along views carry O.L.D. and the four stay center
    spacings of the old plan, as "O.L.D. <value>mm" and "<value>mm", with HW-1's hand-worked
    values (rear_old 123), and each stay's length."""
    values = dict(HW1["values"], design_name="HW-1")
    frame = solve(values)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    chain = chainstay_along(frame, side, rear_old=values["rear_old"],
                            dropout_thickness=values["dropout_thickness"],
                            bb_shell_od=values["bb_shell_od"],
                            bb_shell_width=values["bb_shell_width"])
    for pair, view in (("chainstay", chain), ("seat_stay", seat_stay_along(frame, side))):
        assert sorted(t.text for t in texts(view)) == sorted(ALONG_LABELS_HW1[pair]), pair


def test_plates_follow_old_not_stays():
    """FR-11, FR-19: the chainstay view's plates are placed by rear_old and dropout_thickness
    alone. With rear_old 130, thickness 10 and the stay ends at different points within the plate
    (CS 132, SS 146), the plates' inner faces are 130 apart and their outer faces 150 apart (by
    hand), measured across the plane, and the O.L.D. dimension reads 130.0."""
    values = dict(defaults(), rear_old=130.0, dropout_thickness=10.0, cs_spacing_dropout=132.0,
                  ss_spacing_dropout=146.0)
    frame = solve(values)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    chain = chainstay_along(frame, side, rear_old=130.0, dropout_thickness=10.0,
                            bb_shell_od=values["bb_shell_od"],
                            bb_shell_width=values["bb_shell_width"])
    plane = Plane(frame, "chainstay")
    across = []
    for tag in ("L", "R"):
        (plate,) = marks(chain.items, f"OutlineChainstayAlongDropout{tag}")[
            f"OutlineChainstayAlongDropout{tag}"].items
        across.append(sorted(p[0] * plane.n[0] + p[1] * plane.n[1] for p in plate.points))
    low, high = sorted(across, key=lambda a: a[0])
    assert high[0] - low[-1] == pytest.approx(130.0, abs=1e-6)  # the inner faces
    assert high[-1] - low[0] == pytest.approx(150.0, abs=1e-6)  # the outer faces
    assert label_of(one_dim(chain, "chainstay", "Old")) == "O.L.D. 130.0mm"


@pytest.mark.parametrize("name,pair", [("fit B", "seat_stay"), ("fit B", "chainstay"),
                                       ("fit BENT", "seat_stay"), ("fit BENT", "chainstay")])
def test_outline_follows_the_taper_along_the_curve(name, pair):
    """FR-18, FR-21: the half-width of a bent stay's outline in its along view, at any point of
    it, is the profile's at the developed distance there (sabcad.tapers.od_along): the distance
    from the drawn center line, sampled densely from the model's own path, is r at each outline
    point (a cylinder's silhouette is r from its projected axis); the stays taper at the dropout
    by default."""
    from sabcad.tapers import od_along
    _, frame, side, view, plane = pick(name, pair)
    dl, _, _, _ = ends(view, pair, plane)
    path = path_of(frame.nodes, plane.left)
    n = math.ceil(path.length / 0.25)
    center = [(path.length * i / n, plane.drawn(path.point_at(path.length * i / n), dl, plane.a))
              for i in range(n + 1)]
    stem = "SeatStay" if pair == "seat_stay" else "Chainstay"
    widths = set()
    for p in center_points(marks(view.items, "Outline")[f"Outline{stem}AlongL"]):
        s, c = min(center, key=lambda sc: math.dist(sc[1], p))
        r = od_along(plane.left, s, path.length) / 2
        widths.add(round(r, 1))
        # the cap and trim lines end on the outline: a point is on an edge or within a cap
        assert (math.dist(c, p) == pytest.approx(r, abs=0.03) or s in (0.0, path.length)
                or math.dist(c, p) < r + 0.03), (p, s)
    assert len(widths) > 3  # the profile varies along the stay: not vacuous
