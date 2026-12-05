# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Tube center lines with bend points (curves plan, Task 1; proposal section 8 oracles).

Expected values come from closed forms and from hand-built polylines, not from the module.
"""

import math

import pytest

from sabcad.tube_shape import Bend, center_line

OUT = (0.0, 1.0, 0.0)
UP = (0.0, 0.0, 1.0)


def dist(p, q):
    return math.dist(p, q)


def dot(u, v):
    return sum(x * y for x, y in zip(u, v))


def sym_expected_length(c, d, r):
    """Proposal section 8: symmetric bend, offset d at c/2, radius r."""
    theta = 2 * math.atan(2 * d / c)
    return 2 * math.sqrt((c / 2) ** 2 + d ** 2) - 2 * r * math.tan(theta / 2) + r * theta


def test_straight_is_chord():
    a, b = (10.0, 0.0, 5.0), (410.0, 30.0, 45.0)
    for bends in ([], [Bend(100, 0, 0, 150)], [Bend(100, 0, 0, 150), Bend(200, 0, 90, 80)]):
        path = center_line(a, b, bends, OUT, UP)
        assert len(path.pieces) == 1
        assert path.length == dist(a, b)
        assert path.start_tangent == pytest.approx([(q - p) / dist(a, b) for p, q in zip(a, b)])
        assert path.end_tangent == pytest.approx(path.start_tangent)


@pytest.mark.parametrize("c,d,r", [(400.0, 20.0, 150.0), (500.0, -35.0, 200.0), (300.0, 10.0, 40.0)])
def test_symmetric_bend_length(c, d, r):
    path = center_line((0, 0, 0), (c, 0, 0), [Bend(c / 2, d, 0, r)], OUT, UP)
    assert path.length == pytest.approx(sym_expected_length(c, abs(d), r), abs=1e-9)
    assert len(path.pieces) == 3
    # a dense polyline of the path agrees (chords of an arc underestimate by a hair)
    n = 20000
    pts = [path.point_at(path.length * i / n) for i in range(n + 1)]
    assert sum(dist(p, q) for p, q in zip(pts, pts[1:])) == pytest.approx(path.length, rel=1e-6)


def test_symmetric_arc_geometry():
    c, d, r = 400.0, 25.0, 150.0
    path = center_line((0, 0, 0), (c, 0, 0), [Bend(c / 2, d, 0, r)], OUT, UP)
    theta = 2 * math.atan(2 * d / c)
    t = r * math.tan(theta / 2)
    leg = math.hypot(c / 2, d)
    center = (c / 2, d - r / math.cos(theta / 2), 0.0)  # on the bisector, below the vertex
    for k in range(1, 20):
        s = leg - t + (r * theta) * k / 20
        p = path.point_at(s)
        assert dist(p, center) == pytest.approx(r, abs=1e-9)
        tan = path.tangent_at(s)
        radial = [(x - y) / r for x, y in zip(p, center)]
        assert dot(tan, radial) == pytest.approx(0, abs=1e-9)


def test_tangency():
    bends = [Bend(120, 30, 20, 100), Bend(260, -25, 70, 60)]
    path = center_line((0, 0, 0), (400, 10, 5), bends, OUT, UP)
    pieces = path.pieces
    assert len(pieces) == 5
    for p, q in zip(pieces, pieces[1:]):
        assert dist(p.point_at(p.length), q.point_at(0)) < 1e-9
        assert dot(p.tangent_at(p.length), q.tangent_at(0)) == pytest.approx(1, abs=1e-12)
    assert path.point_at(0) == pytest.approx((0, 0, 0))
    assert path.point_at(path.length) == pytest.approx((400, 10, 5))


def test_point_and_tangent_at():
    path = center_line((0, 0, 0), (400, 0, 0), [Bend(200, 30, 0, 120)], OUT, UP)
    # tangent against the dense polyline of the path's own points (central differences)
    h = 1e-3
    for i in range(1, 40):
        s = path.length * i / 40
        p0, p1 = path.point_at(s - h), path.point_at(s + h)
        v = [(q - p) / dist(p0, p1) for p, q in zip(p0, p1)]
        assert dot(v, path.tangent_at(s)) == pytest.approx(1, abs=1e-6)
        assert dist(p0, p1) == pytest.approx(2 * h, abs=1e-6)  # arc-length parametrized
    # first leg: a straight line from the start along the chord-to-vertex direction
    leg = math.hypot(200, 30)
    p = path.point_at(30.0)
    assert p == pytest.approx((30 * 200 / leg, 30 * 30 / leg, 0))
    assert path.tangent_at(0) == pytest.approx((200 / leg, 30 / leg, 0))
    assert path.tangent_at(path.length) == pytest.approx((200 / leg, -30 / leg, 0))
    assert path.start_tangent == pytest.approx(path.tangent_at(0))
    assert path.end_tangent == pytest.approx(path.tangent_at(path.length))


def test_plane_angle():
    a, b = (0, 0, 0), (400, 0, 0)
    plan = center_line(a, b, [Bend(200, 30, 0, 100)], OUT, UP)
    side = center_line(a, b, [Bend(200, 30, 90, 100)], OUT, UP)
    back = center_line(a, b, [Bend(200, 30, 180, 100)], OUT, UP)
    diag = center_line(a, b, [Bend(200, 30, 45, 100)], OUT, UP)
    n = 200
    for path, ok in ((plan, lambda p: abs(p[2]) < 1e-9 and p[1] >= -1e-9),
                     (side, lambda p: abs(p[1]) < 1e-9 and p[2] >= -1e-9),
                     (back, lambda p: abs(p[2]) < 1e-9 and p[1] <= 1e-9)):
        assert all(ok(path.point_at(path.length * i / n)) for i in range(n + 1))
    assert max(diag.point_at(diag.length * i / n)[1] for i in range(n + 1)) > 0
    pts = [diag.point_at(diag.length * i / n) for i in range(n + 1)]
    assert all(p[1] == pytest.approx(p[2], abs=1e-9) for p in pts)  # plane at 45 deg
    # a bend of the same size is the same length in any plane
    assert plan.length == pytest.approx(side.length, abs=1e-9)


def test_two_points_s_bend():
    c, d1, d2, r = 600.0, 30.0, -30.0, 100.0
    p1, p2 = (200.0, d1), (400.0, d2)
    path = center_line((0, 0, 0), (c, 0, 0), [Bend(400, d2, 0, r), Bend(200, d1, 0, r)], OUT, UP)
    verts = [(0.0, 0.0), p1, p2, (c, 0.0)]
    legs = [dist(u, v) for u, v in zip(verts, verts[1:])]
    dirs = [math.atan2(v[1] - u[1], v[0] - u[0]) for u, v in zip(verts, verts[1:])]
    turns = [abs(math.remainder(b - a, 2 * math.pi)) for a, b in zip(dirs, dirs[1:])]
    expected = sum(legs) - sum(2 * r * math.tan(th / 2) - r * th for th in turns)
    assert path.length == pytest.approx(expected, abs=1e-9)
    assert len(path.pieces) == 5
    # the S: first arc bends one way (+y vertex), second the other
    mid = path.point_at(path.length / 2)
    assert mid[1] == pytest.approx(0, abs=0.5)
    assert max(path.point_at(path.length * i / 400)[1] for i in range(401)) < d1
    assert min(path.point_at(path.length * i / 400)[1] for i in range(401)) > d2
    assert path.end_tangent == pytest.approx((math.cos(dirs[-1]), math.sin(dirs[-1]), 0))


def test_mirror():
    a, b = (0, 0, 0), (400, 20, 10)
    bends = [Bend(120, 30, 0, 100), Bend(260, -25, 90, 60)]
    left = center_line(a, b, bends, OUT, UP)
    mirror = lambda p: (p[0], -p[1], p[2])
    right = center_line(mirror(a), mirror(b), bends, mirror(OUT), UP)
    assert right.length == pytest.approx(left.length, abs=1e-9)
    for i in range(101):
        s = left.length * i / 100
        assert right.point_at(s) == pytest.approx(mirror(left.point_at(s)), abs=1e-9)
        assert right.tangent_at(s) == pytest.approx(mirror(left.tangent_at(s)), abs=1e-9)


def test_zero_offset_bend_is_absent():
    a, b = (0, 0, 0), (400, 0, 0)
    one = center_line(a, b, [Bend(100, 0, 0, 150), Bend(200, 30, 0, 100)], OUT, UP)
    ref = center_line(a, b, [Bend(200, 30, 0, 100)], OUT, UP)
    assert one.length == ref.length and len(one.pieces) == len(ref.pieces) == 3


def test_overlap_and_overrun_refused():
    a, b = (0, 0, 0), (400, 0, 0)
    with pytest.raises(ValueError, match="tangent"):
        center_line(a, b, [Bend(200, 60, 0, 1000)], OUT, UP)  # tangent longer than its legs
    with pytest.raises(ValueError, match="overlap"):
        center_line(a, b, [Bend(180, 40, 0, 300), Bend(220, -40, 0, 300)], OUT, UP)
    with pytest.raises(ValueError, match="position"):
        center_line(a, b, [Bend(450, 40, 0, 50)], OUT, UP)


def _turn(d1, d2):
    return math.acos(dot(d1, d2) / (math.hypot(*d1) * math.hypot(*d2)))


def _check_touching(path, chord_dir=(1.0, 0.0, 0.0)):
    from sabcad.tube_shape import EPS, Line
    assert all(p.length >= EPS for p in path.pieces)
    for t in (path.start_tangent, path.end_tangent, path.tangent_at(0), path.tangent_at(path.length)):
        assert math.hypot(*t) == pytest.approx(1, abs=1e-12)
    for p, q in zip(path.pieces, path.pieces[1:]):
        assert dot(p.tangent_at(p.length), q.tangent_at(0)) == pytest.approx(1, abs=1e-9)
    assert path.length == pytest.approx(sum(p.length for p in path.pieces), abs=1e-12)
    assert all(dot(p.tangent_at(0), chord_dir) > 0 for p in path.pieces if isinstance(p, Line))


def test_arc_touching_a():
    leg = math.hypot(100, 30)
    theta = math.atan(30 / 100) + math.atan(30 / 300)
    r = leg / math.tan(theta / 2)
    path = center_line((0, 0, 0), (400, 0, 0), [Bend(100, 30, 0, r)], OUT, UP)
    assert len(path.pieces) == 2  # arc, line
    _check_touching(path)
    assert path.point_at(0) == pytest.approx((0, 0, 0))


def test_arc_touching_b():
    leg = math.hypot(100, 30)
    theta = math.atan(30 / 100) + math.atan(30 / 300)
    r = leg / math.tan(theta / 2)
    path = center_line((400, 0, 0), (0, 0, 0), [Bend(100, 30, 0, r)], OUT, UP)
    _check_touching(path, (-1.0, 0.0, 0.0))
    assert path.point_at(path.length) == pytest.approx((0, 0, 0))


def test_arcs_touching_each_other():
    verts = [(0, 0), (200, 30), (400, -30), (600, 0)]
    d = [(q[0] - p[0], q[1] - p[1], 0) for p, q in zip(verts, verts[1:])]
    t1, t2 = math.tan(_turn(d[0], d[1]) / 2), math.tan(_turn(d[1], d[2]) / 2)
    r = math.hypot(*d[1][:2]) / (t1 + t2)
    path = center_line((0, 0, 0), (600, 0, 0), [Bend(200, 30, 0, r), Bend(400, -30, 0, r)], OUT, UP)
    assert len(path.pieces) == 4  # line, arc, arc, line
    _check_touching(path)


def test_microscopic_overlap_snaps_without_backward_line():
    verts = [(0, 0), (200, 30), (400, -30), (600, 0)]
    d = [(q[0] - p[0], q[1] - p[1], 0) for p, q in zip(verts, verts[1:])]
    t1, t2 = math.tan(_turn(d[0], d[1]) / 2), math.tan(_turn(d[1], d[2]) / 2)
    r = (math.hypot(*d[1][:2]) + 1e-12) / (t1 + t2)
    path = center_line((0, 0, 0), (600, 0, 0), [Bend(200, 30, 0, r), Bend(400, -30, 0, r)], OUT, UP)
    assert len(path.pieces) == 4
    _check_touching(path)
