# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Bend inputs, tube lengths along the curve, refusals and warnings (curves plan, Task 2;
PRD 5.2, 5.3, FR-5). Every expected value is a closed form or a hand-built construction from
the nodes, never read back from the code under test.
"""

import json
import math
from pathlib import Path

import pytest

from sabcad import tapers
from sabcad.curves import bend_axes, path_of
from sabcad.dropouts import TANG_DISTANCE
from sabcad.params import GROUPS, PARAMS
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.stay_tops import length_to_tip
from sabcad.validate import check

BASELINE = json.loads((Path(__file__).parent / "data" / "straight_numbers.json").read_text())

# tube -> (label, the positions of the straight design these tests are built on, default plane)
BENDABLE = {
    "chainstay": ("Chainstay", (150.0, 250.0), 0.0),
    "seat_stay": ("Seat stay", (250.0, 400.0), 0.0),
    "fork_blade": ("Fork blade", (60.0, 150.0), 90.0),
}


def vals(**changes):
    v = straight_defaults()
    v.update(changes)
    return v


def solved(**changes):
    frame, problems = check(vals(**changes))
    assert not problems, problems
    return frame


def tube(frame, name):
    return next(t for t in frame.tubes if t.name == name)


def chord(frame, name):
    t = tube(frame, name)
    return math.dist(frame.nodes[t.start], frame.nodes[t.end])


def messages(problems):
    return [p.message for p in problems]


def names_of(problems):
    return {n for p in problems for n in p.params}


def unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return tuple(x / n for x in v)


def sub(p, q):
    return tuple(x - y for x, y in zip(p, q))


def add(p, q):
    return tuple(x + y for x, y in zip(p, q))


def mul(v, k):
    return tuple(x * k for x in v)


def dot(u, v):
    return sum(x * y for x, y in zip(u, v))


# ---- the 24 inputs (PRD 5.2) -----------------------------------------------------------


def test_bend_inputs():
    """PRD 5.2: 24 inputs in group "Curves" after "Tapers", per tube and point, with the
    plan's labels, units, ranges and defaults."""
    assert GROUPS[-2:] == ("Tapers", "Curves")
    curves = [p for p in PARAMS if p.group == "Curves"]
    assert PARAMS[-24:] == tuple(curves) and len(curves) == 24
    # The defaults curve the stays and the fork blade (PRD 5.2): tube -> per bend point
    # (position, offset, radius).
    defaults_of = {
        "chainstay": ((200.0, 20.0, 300.0), (330.0, 22.0, 300.0)),
        "seat_stay": ((250.0, 16.0, 300.0), (380.0, 10.0, 300.0)),
        "fork_blade": ((150.0, -22.0, 250.0), (150.0, 0.0, 150.0)),
    }
    expected = []
    for t, (label, _, plane) in BENDABLE.items():
        for k in (1, 2):
            pre = f"{t}_bend{k}"
            pos, offset, radius = defaults_of[t][k - 1]
            expected += [
                (f"{pre}_pos", f"{label} bend {k} position", "mm", pos, 20, 1000),
                (f"{pre}_offset", f"{label} bend {k} offset", "mm", offset, -80, 80),
                (f"{pre}_plane", f"{label} bend {k} plane", "deg", plane, 0, 180),
                (f"{pre}_radius", f"{label} bend {k} radius", "mm", radius, 20, 1000),
            ]
    got = [(p.name, p.label, p.unit, p.default, p.minimum, p.maximum) for p in curves]
    assert got == expected
    assert all(p.step == 0.01 for p in curves)


# ---- out and up per tube ---------------------------------------------------------------


@pytest.mark.parametrize("side, a, b", [
    (1, (-410.0, 70.5, 70.0), (0.0, 20.0, 0.0)),
    (-1, (-410.0, -70.5, 70.0), (0.0, -20.0, 0.0)),
])
def test_bend_axes_stay(side, a, b):
    """Decision: a stay's `out` is horizontal, perpendicular to the chord and away from the
    centre plane (left, +y, points left); `up` is chord x out, with a positive z."""
    out, up = bend_axes(a, b, side=side)
    cx, cy = b[0] - a[0], b[1] - a[1]
    norm = math.hypot(cx, cy)
    # the two horizontal perpendiculars are +-(-cy, cx)/norm; pick the one away from y = 0
    perp = (-cy / norm, cx / norm, 0.0)
    want = perp if perp[1] * side > 0 else mul(perp, -1)
    assert out == pytest.approx(want, abs=1e-12)
    c = unit(sub(b, a))
    assert math.sqrt(dot(up, up)) == pytest.approx(1.0)
    assert dot(up, c) == pytest.approx(0.0, abs=1e-12)
    assert dot(up, out) == pytest.approx(0.0, abs=1e-12)
    assert up[2] > 0


def test_bend_axes_stay_mirror():
    """Mirrored stays: the right's out is the left's with y negated; up is the same."""
    out_l, up_l = bend_axes((-410.0, 70.5, 70.0), (0.0, 20.0, 0.0), side=1)
    out_r, up_r = bend_axes((-410.0, -70.5, 70.0), (0.0, -20.0, 0.0), side=-1)
    assert out_r == pytest.approx((out_l[0], -out_l[1], out_l[2]), abs=1e-12)
    assert up_r == pytest.approx((up_l[0], -up_l[1], up_l[2]), abs=1e-12)


@pytest.mark.parametrize("side", [1, -1])
def test_bend_axes_blade(side):
    """Decision: a blade's `up` is the unit vector perpendicular to the chord, in the
    chord/rake plane, pointing along the rake (away from the steering axis); `out` is
    perpendicular to both, away from the centre plane."""
    ha = math.radians(72.0)
    rake = (math.sin(ha), 0.0, math.cos(ha))  # forward, perpendicular to the axis
    a = (200.0, 50.8 * side, 0.0)  # dropout
    b = (a[0] - 345.0 * math.cos(ha) - 45.0 * rake[0], 35.0 * side,
         345.0 * math.sin(ha) - 45.0 * rake[2])  # crown, on the steering axis side of a
    out, up = bend_axes(a, b, side=side, rake=rake)
    c = unit(sub(b, a))
    # rake's part perpendicular to the chord, by Gram-Schmidt
    want = unit(sub(rake, mul(c, dot(rake, c))))
    assert up == pytest.approx(want, abs=1e-12)
    assert dot(up, rake) > 0
    assert dot(out, c) == pytest.approx(0.0, abs=1e-12)
    assert dot(out, up) == pytest.approx(0.0, abs=1e-12)
    assert math.sqrt(dot(out, out)) == pytest.approx(1.0)
    assert out[1] * side > 0


# ---- straight invariance ---------------------------------------------------------------


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("taper", ["taper", "plain"])
def test_straight_numbers_unchanged(layout, taper):
    """Review focus 1: with every offset 0 every number equals the value recorded before
    curves (tests/data/straight_numbers.json), exactly; chord_length is new and equals the
    tube length; no tube carries a bend."""
    changes = {"layout": layout, "seat_stay_offset": 25.0}  # as recorded: then the default
    if taper == "plain":
        changes.update(chainstay_taper_length=0.0, seat_stay_taper_length=0.0)
    frame = solved(**changes)
    numbers = {k: v for k, v in frame.numbers.items() if not k.startswith("chord_length:")}
    assert numbers == BASELINE[f"{layout}-{taper}"]
    for base in BENDABLE:
        for side in "lr":
            name = f"{base}_{side}"
            assert frame.numbers[f"chord_length:{name}"] == frame.numbers[f"tube_length:{name}"]
    assert all(t.bends == () for t in frame.tubes)
    assert not [w for w in frame.warnings if "bend" in w.message.lower()]


def test_zero_offset_points_are_absent():
    """PRD 5.2: a point with offset 0 is absent, whatever its position, radius or plane."""
    plain = solve(vals())
    other = solve(vals(chainstay_bend1_pos=300.0, chainstay_bend1_radius=999.0,
                       chainstay_bend2_plane=45.0, fork_blade_bend1_pos=1000.0))
    assert other.numbers == plain.numbers and other.tubes == plain.tubes


# ---- lengths along the curve (PRD 5.3) ---------------------------------------------------


def developed_one(c, pos, d, r):
    """The developed length with one bend of offset d at `pos` on a chord c, radius r:
    the two legs, less the tangent lengths, plus the arc."""
    d = abs(d)
    theta = math.atan2(d, pos) + math.atan2(d, c - pos)
    return (math.hypot(pos, d) + math.hypot(c - pos, d)
            - 2 * r * math.tan(theta / 2) + r * theta)


@pytest.mark.parametrize("base", list(BENDABLE))
@pytest.mark.parametrize("offset, plane", [(25.0, 0.0), (-25.0, 0.0), (25.0, 90.0),
                                           (25.0, 180.0), (-25.0, 37.0)])
def test_developed_and_chord_length(base, offset, plane):
    """PRD 5.3: tube_length is the developed length, chord_length the node-to-node
    distance, on both sides; the offset is perpendicular to the chord whatever its plane."""
    pre = f"{base}_bend1"
    straight = solved()
    frame = solved(**{f"{pre}_offset": offset, f"{pre}_plane": plane, f"{pre}_pos": 200.0,
                      f"{pre}_radius": 120.0})
    c = chord(straight, f"{base}_l")
    want = developed_one(c, 200.0, offset, 120.0)
    for side in "lr":
        name = f"{base}_{side}"
        assert frame.numbers[f"chord_length:{name}"] == pytest.approx(
            chord(frame, name), abs=1e-12)
        assert frame.numbers[f"tube_length:{name}"] == pytest.approx(want, abs=1e-9)
        assert len(tube(frame, name).bends) == 1
    assert want > c


def test_developed_length_s_bend():
    """Two bends of opposite offset: three legs, two arcs of their own radii."""
    straight = solved()
    c = chord(straight, "chainstay_l")
    p1, p2, d, r1, r2 = 150.0, 250.0, 20.0, 100.0, 80.0
    leg2 = math.hypot(p2 - p1, 2 * d)
    turn1 = math.atan2(d, p1) + math.atan2(2 * d, p2 - p1)
    turn2 = math.atan2(d, c - p2) + math.atan2(2 * d, p2 - p1)
    want = (math.hypot(p1, d) + leg2 + math.hypot(c - p2, d)
            - 2 * r1 * math.tan(turn1 / 2) - 2 * r2 * math.tan(turn2 / 2)
            + r1 * turn1 + r2 * turn2)
    frame = solved(chainstay_bend1_offset=d, chainstay_bend2_offset=-d,
                   chainstay_bend1_radius=r1, chainstay_bend2_radius=r2)
    assert frame.numbers["tube_length:chainstay_l"] == pytest.approx(want, abs=1e-9)


def test_other_numbers_do_not_move():
    """Review focus 4, FR-5: frame geometry never moves: bending stays and blades changes no
    node and no number but the bent tubes' own lengths and the seat stay tip."""
    plain = solved()
    bent = solved(chainstay_bend1_offset=20.0, seat_stay_bend1_offset=-15.0,
                  fork_blade_bend1_offset=12.0)
    assert bent.nodes == plain.nodes
    moved = {k for k in plain.numbers if bent.numbers[k] != plain.numbers[k]}
    assert moved == {f"tube_length:{b}_{s}" for b in BENDABLE for s in "lr"} | {"seat_stay_tip"}


def test_seat_stay_tip_along_the_curve():
    """PRD 5.3: seat_stay_tip is the developed length plus what the tip adds beyond the top
    node; the top end sees the stay's end leg, from the last bend point to the top node."""
    plain = solved()
    pos, d, r = 250.0, 30.0, 150.0
    bent = solved(seat_stay_bend1_offset=d, seat_stay_bend1_plane=90.0)
    top, drop = bent.nodes["ss_top_l"], bent.nodes["ss_dropout_l"]
    c = unit(sub(top, drop))
    # up: perpendicular to the chord, +z (plane 90)
    side = unit(sub((0, 0, 1), mul(c, c[2])))
    vertex = add(add(drop, mul(c, pos)), mul(side, d))
    end_leg = unit(sub(top, vertex))
    stay_od = 16.0  # the stay's diameter at its top end: tapered at the dropout end only
    length = bent.numbers["tube_length:seat_stay_l"]
    pseudo = sub(top, mul(end_leg, 100.0))
    beyond = length_to_tip(
        dropout_end=pseudo, top_node=top, stay_od=stay_od, style="capped", cap_angle_deg=0.0,
        receiving_axis=(bent.nodes["bb"], bent.nodes["seat_tube_top"]),
        receiving_od=28.6) - 100.0
    assert bent.numbers["seat_stay_tip"] == pytest.approx(length + beyond, abs=1e-6)
    assert bent.numbers["seat_stay_tip"] != plain.numbers["seat_stay_tip"]


# ---- tapers measured along the developed length (PRD 5.2) --------------------------------


def test_physical_length_is_developed():
    """PRD 5.2: the physical length of a bent stay is its developed length less the tang."""
    straight = solved()
    c = chord(straight, "chainstay_l")
    frame = solved(chainstay_bend1_offset=30.0, chainstay_bend1_pos=200.0)
    t = tube(frame, "chainstay_l")
    assert tapers.physical_length(frame, t) == pytest.approx(
        developed_one(c, 200.0, 30.0, 150.0) - TANG_DISTANCE["chainstay"], abs=1e-9)
    assert tapers.physical_length(straight, tube(straight, "chainstay_l")) == \
        pytest.approx(c - TANG_DISTANCE["chainstay"], abs=1e-9)


@pytest.mark.parametrize("end", ["dropout", "bb"])
def test_od_at_node_along_the_curve(end):
    """PRD 5.2: s runs along the developed length from the tube's physical end, so the OD at
    the far end of a bent chainstay is the profile at developed length - tang, from
    either tapered end."""
    c = chord(solved(chainstay_taper_end=end), "chainstay_l")  # the BB spacing follows the OD
    phys = developed_one(c, 200.0, 30.0, 150.0) - TANG_DISTANCE["chainstay"]
    length = math.floor(phys * 100) / 100  # as long as the bent tube: too long for its chord
    frame = solved(chainstay_bend1_offset=30.0, chainstay_bend1_pos=200.0,
                   chainstay_taper_end=end, chainstay_taper_length=float(length))
    t = tube(frame, "chainstay_l")
    far, near = (t.start, t.end) if end == "dropout" else (t.end, t.start)
    assert tapers.od_at_node(frame, t, far) == pytest.approx(
        16.0 + 6.2 * min(1.0, phys / length), abs=1e-9)  # 22.2: its straight chord gives less
    assert tapers.od_at_node(frame, t, near) == pytest.approx(16.0, abs=1e-9)


def test_taper_too_long_uses_developed_length():
    """FR-5: a taper may be as long as the physical developed length: a bent tube accepts
    the length that its chord does not, and a hundredth more is refused."""
    c = chord(solved(), "chainstay_l")
    phys = developed_one(c, 200.0, 40.0, 150.0) - TANG_DISTANCE["chainstay"]
    assert phys - (c - TANG_DISTANCE["chainstay"]) > 0.05
    ok = math.floor(phys * 100) / 100
    bend = dict(chainstay_bend1_offset=40.0, chainstay_bend1_pos=200.0)
    assert not check(vals(chainstay_taper_length=ok, **bend))[1]
    problems = check(vals(chainstay_taper_length=ok + 0.01, **bend))[1]
    assert names_of(problems) == {"chainstay_taper_length"}
    assert "longer than the chainstay itself" in problems[0].message
    # the same length is refused on the straight tube, whose chord is shorter
    assert names_of(check(vals(chainstay_taper_length=ok))[1]) == {"chainstay_taper_length"}


def test_outline_profile_along_the_curve():
    """Drawing fractions are of the developed length: the taper's breakpoints sit at
    (tang) and (tang + taper length) from the dropout end along the curve."""
    frame = solved(chainstay_bend1_offset=30.0, chainstay_bend1_pos=200.0)
    c = chord(solved(), "chainstay_l")
    big_l = developed_one(c, 200.0, 30.0, 150.0)
    prof = tapers.outline_profile(frame, tube(frame, "chainstay_l"))
    t0, t1 = TANG_DISTANCE["chainstay"], TANG_DISTANCE["chainstay"] + 250.0
    want = [(0.0, 22.2), (1 - t1 / big_l, 22.2), (1 - t0 / big_l, 16.0), (1.0, 16.0)]
    assert [f for f, _ in prof] == pytest.approx([f for f, _ in want], abs=1e-9)
    assert [od for _, od in prof] == pytest.approx([od for _, od in want], abs=1e-9)


# ---- refusals (FR-5) -------------------------------------------------------------------


def one_bend(base, **changes):
    """A small bend of radius 30 at point 1 of `base`."""
    pre = f"{base}_bend1"
    kw = {f"{pre}_offset": 5.0, f"{pre}_radius": 30.0, f"{pre}_pos": 150.0}
    kw.update({f"{pre}_{k}" if not k.startswith(base) else k: v for k, v in changes.items()})
    return kw


@pytest.mark.parametrize("base", list(BENDABLE))
def test_point_near_the_far_end(base):
    """FR-5: a point within 20 mm of the far node is refused, naming its position; exactly
    20 mm from it is allowed."""
    c = chord(solved(), f"{base}_l")
    pos = f"{base}_bend1_pos"
    inside = check(vals(**one_bend(base, pos=c - 20.0 - 1e-6)))[1]
    assert not inside, inside
    outside = check(vals(**one_bend(base, pos=c - 20.0 + 1e-3)))[1]
    assert pos in names_of(outside) and "20" in outside[0].message


@pytest.mark.parametrize("base", list(BENDABLE))
def test_point_near_the_dropout(base):
    """FR-5: the input range puts a point at least 20 mm from the dropout end."""
    plate = dict(rear_dropout="plate", front_dropout="plate")  # no tang on an arc (FR-5)
    assert not check(vals(**one_bend(base, pos=20.0), **plate))[1]
    assert f"{base}_bend1_pos" in names_of(check(vals(**one_bend(base, pos=19.99), **plate))[1])


def test_point_two_not_farther():
    """FR-5: point 2 must be farther from the dropout than point 1, when both bend."""
    kw = dict(chainstay_bend1_offset=10.0, chainstay_bend2_offset=-10.0,
              chainstay_bend1_pos=200.0, chainstay_bend1_radius=30.0,
              chainstay_bend2_radius=30.0)
    for pos2 in (200.0, 150.0):
        problems = check(vals(chainstay_bend2_pos=pos2, **kw))[1]
        assert names_of(problems) >= {"chainstay_bend1_pos", "chainstay_bend2_pos"}
        assert any("farther" in m for m in messages(problems))
    # a hundredth farther is ordered (the arcs then overlap, a different refusal)
    problems = check(vals(chainstay_bend2_pos=200.01, **kw))[1]
    assert not any("farther" in m for m in messages(problems))
    # a point with no offset is absent, so it cannot be out of order
    ok = dict(kw, chainstay_bend2_offset=0.0)
    assert not check(vals(chainstay_bend2_pos=150.0, **ok))[1]


def test_radius_below_od_constant_od():
    """FR-5: a radius below the tube's OD at the point is refused, naming the radius; equal
    is allowed."""
    base = dict(chainstay_taper_length=0.0, chainstay_bend1_offset=10.0,
                chainstay_bend1_pos=200.0)
    assert not check(vals(chainstay_bend1_radius=22.2, **base))[1]
    problems = check(vals(chainstay_bend1_radius=22.19, **base))[1]
    assert "chainstay_bend1_radius" in names_of(problems)
    assert "chainstay_od" in names_of(problems)


def test_radius_below_od_uses_the_profile():
    """FR-5, review focus 2: the OD at the arc is the profile along the developed length, at
    the arc's middle. A 40 mm chainstay tapering from 30 mm at the BB end over 400 mm (plate
    dropouts, so it ends at its node): the limit R satisfies R = OD(middle of its arc)."""
    d, pos = 10.0, 100.0
    kw = dict(rear_dropout="plate", chainstay_od=40.0, chainstay_wall=0.8,
              chainstay_taper_end="bb", chainstay_taper_od=30.0, chainstay_taper_length=400.0,
              chainstay_bend1_offset=d, chainstay_bend1_pos=pos)
    c = chord(solved(**{k: v for k, v in kw.items() if "bend" not in k}), "chainstay_l")

    def od_mid(r):
        theta = math.atan2(d, pos) + math.atan2(d, c - pos)
        t = r * math.tan(theta / 2)
        s_mid = math.hypot(pos, d) - t + r * theta / 2  # from the dropout node
        from_bb = developed_one(c, pos, d, r) - s_mid
        return 30.0 + 10.0 * min(1.0, from_bb / 400.0)

    r = 35.0
    for _ in range(50):
        r = od_mid(r)
    limit = r
    assert limit > 35.0
    for radius, refused in ((limit - 0.02, True), (limit + 0.02, False)):
        problems = check(vals(chainstay_bend1_radius=radius, **kw))[1]
        assert ("chainstay_bend1_radius" in names_of(problems)) == refused, radius
        if not refused:
            assert not problems


def test_arc_longer_than_its_leg():
    """FR-5: a bend whose tangent length R tan(theta/2) exceeds its shorter leg is refused,
    naming the bend's inputs; equal to the leg is allowed."""
    c = chord(solved(), "chainstay_l")
    pos, d = 150.0, 30.0
    theta = math.atan2(d, pos) + math.atan2(d, c - pos)
    limit = min(math.hypot(pos, d), math.hypot(c - pos, d)) / math.tan(theta / 2)
    assert 20 < limit < 1000
    r = math.floor(limit * 100) / 100
    kw = dict(chainstay_bend1_offset=d, chainstay_bend1_pos=pos, rear_dropout="plate")
    assert not check(vals(chainstay_bend1_radius=r, **kw))[1]
    problems = check(vals(chainstay_bend1_radius=r + 0.01, **kw))[1]
    assert names_of(problems) >= {"chainstay_bend1_radius", "chainstay_bend1_offset",
                                  "chainstay_bend1_pos"}
    assert "chainstay_bend1_radius" in problems[0].params


def test_arcs_overlapping():
    """FR-5: two arcs whose tangent lengths sum to more than the leg between are refused;
    at the leg exactly they are allowed (the arcs touch)."""
    p1, p2, d = 150.0, 250.0, 20.0
    c = chord(solved(), "chainstay_l")
    turn1 = math.atan2(d, p1) + math.atan2(2 * d, p2 - p1)
    turn2 = math.atan2(d, c - p2) + math.atan2(2 * d, p2 - p1)
    limit = math.hypot(p2 - p1, 2 * d) / (math.tan(turn1 / 2) + math.tan(turn2 / 2))
    r = math.floor(limit * 100) / 100
    kw = dict(chainstay_bend1_offset=d, chainstay_bend2_offset=-d)
    assert not check(vals(chainstay_bend1_radius=r, chainstay_bend2_radius=r, **kw))[1]
    problems = check(vals(chainstay_bend1_radius=r + 0.01, chainstay_bend2_radius=r + 0.01,
                          **kw))[1]
    assert names_of(problems) >= {"chainstay_bend1_radius", "chainstay_bend2_radius"}
    assert any("overlap" in m for m in messages(problems))


# -- left and right too close

R_CLOSE = 40.0
POS_CLOSE = 200.0


def min_y_left(frame, offset):
    """The least y of the left chainstay's centre line, by building the fillet from the
    vertex: the circle through the tangent points about its centre, sampled finely."""
    t = tube(frame, "chainstay_l")
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    c = unit(sub(b, a))
    out = unit((-c[1], c[0], 0.0))
    out = out if out[1] > 0 else mul(out, -1)
    vertex = add(add(a, mul(c, POS_CLOSE)), mul(out, offset))
    d1, d2 = unit(sub(vertex, a)), unit(sub(b, vertex))
    theta = math.acos(dot(d1, d2))
    tl = R_CLOSE * math.tan(theta / 2)
    t1 = sub(vertex, mul(d1, tl))
    centre = add(vertex, mul(unit(sub(d2, d1)), R_CLOSE / math.cos(theta / 2)))
    ys = [a[1], b[1], t1[1], add(vertex, mul(d2, tl))[1]]
    n = 4000
    for i in range(n + 1):
        phi = theta * i / n
        ys.append(centre[1] + (t1[1] - centre[1]) * math.cos(phi)
                  + R_CLOSE * d1[1] * math.sin(phi))
    return min(ys)


def test_left_and_right_too_close():
    """FR-5: left and right tubes closer than OD + 1 mm are refused, naming the bend inputs
    and the tube's OD. The closest approach of two mirrored tubes is 2 x the least y of one
    (mirror symmetry), so the limit offset is where 2 y_min = OD + 1."""
    straight = solved(chainstay_taper_length=0.0)
    od = 22.2

    def gap(offset):
        frame = solve(vals(chainstay_taper_length=0.0, chainstay_bend1_pos=POS_CLOSE,
                           chainstay_bend1_radius=R_CLOSE, chainstay_bend1_offset=offset))
        return 2 * min_y_left(frame, offset)

    lo, hi = 0.0, 80.0  # |offset| inward; the gap falls as it grows
    assert gap(-lo) > od + 1 > gap(-hi)
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if gap(-mid) >= od + 1 else (lo, mid)
    limit = math.floor(lo * 100) / 100
    kw = dict(chainstay_taper_length=0.0, chainstay_bend1_pos=POS_CLOSE,
              chainstay_bend1_radius=R_CLOSE)
    ok = check(vals(chainstay_bend1_offset=-(limit - 0.02), **kw))[1]
    assert not ok, ok
    bad = check(vals(chainstay_bend1_offset=-(limit + 0.02), **kw))[1]
    close = [p for p in bad if "apart" in p.message]
    assert len(close) == 1
    assert {"chainstay_bend1_offset", "chainstay_od"} <= set(close[0].params)
    assert straight.numbers["chord_length:chainstay_l"] > 0


def test_straight_stays_that_cross_are_not_refused():
    """FR-5a: seat stays may meet or cross at the top by design; the closeness rule is only for
    bent tubes, so a straight design is accepted as before."""
    assert not check(vals(ss_overlap=40.0))[1]


# ---- warnings (FR-5) -------------------------------------------------------------------


def radius_warnings(frame):
    return [w for w in frame.warnings if "radius" in w.message]


def test_radius_below_three_od_warns():
    """FR-5: a radius of at least 1 x OD but below 3 x OD is warned, naming the radius."""
    base = dict(chainstay_taper_length=0.0, chainstay_bend1_offset=10.0,
                chainstay_bend1_pos=200.0)
    assert not radius_warnings(solved(chainstay_bend1_radius=3 * 22.2, **base))
    frame = solved(chainstay_bend1_radius=66.59, **base)
    (w,) = radius_warnings(frame)
    assert w.params == ("chainstay_bend1_radius", "chainstay_od")
    assert w.message.isascii() and "chainstay" in w.message.lower()


def tangent_warnings(frame):
    return [w for w in frame.warnings if "tangent" in w.message]


def test_end_tangent_more_than_15_degrees():
    """FR-5: an end tangent more than 15 degrees off the chord is warned. One bend of offset d
    at pos leaves the dropout end atan(d/pos) and the far end atan(d/(C - pos)) off the
    chord; exactly 15 is not warned."""
    c = chord(solved(), "chainstay_l")
    kw = dict(chainstay_taper_length=0.0, chainstay_bend1_radius=100.0)
    # far end: pos 300, so the far leg is c - 300 long
    far = (c - 300.0) * math.tan(math.radians(15.0))
    floor = math.floor(far * 100) / 100
    base = dict(kw, chainstay_bend1_pos=300.0)
    assert not tangent_warnings(solved(chainstay_bend1_offset=floor, **base))
    (w,) = tangent_warnings(solved(chainstay_bend1_offset=floor + 0.01, **base))
    assert w.params[0] == "chainstay_bend1_offset" and "chainstay_bend1_pos" in w.params
    # dropout end: pos 60
    near = 60.0 * math.tan(math.radians(15.0))
    floor = math.floor(near * 100) / 100
    base = dict(kw, chainstay_bend1_pos=60.0, chainstay_bend1_radius=40.0)
    assert not tangent_warnings(solved(chainstay_bend1_offset=floor, **base))
    assert len(tangent_warnings(solved(chainstay_bend1_offset=floor + 0.01, **base))) == 1


# ---- hellenic stays pass the seat tube along their curve -----------------------------


def test_hellenic_clearance_follows_the_curve():
    """FR-5: the hellenic stays' clearance of the seat tube uses the stay's real centre line.
    A stay that bends toward the seat tube is refused by the distance of its curve, which
    the problem reports; here against a dense sample of the curve."""
    kw = dict(layout="hellenic", seat_stay_bend1_offset=-80.0, seat_stay_bend1_plane=0.0,
              seat_stay_bend1_pos=250.0, seat_stay_bend1_radius=150.0)
    frame, problems = check(vals(**kw))
    stay_problems = [p for p in problems if "seat tube's centre" in p.message]
    straight = check(vals(layout="hellenic"))[1]
    assert not straight
    assert stay_problems, problems
    # the reported gap is the least distance from the dense sample of the left or right stay
    reported = float(stay_problems[0].message.split("pass ")[1].split(" mm")[0])
    solved_frame = solve(vals(**kw))
    n = solved_frame.nodes
    best = math.inf
    for side in "lr":
        path = path_of(solved_frame.nodes, tube(solved_frame, f"seat_stay_{side}"))
        axis = unit(sub(n["seat_tube_top"], n["bb"]))
        for i in range(0, 20001):
            p = path.point_at(path.length * i / 20000)
            v = sub(p, n["bb"])
            along = max(0.0, min(math.dist(n["bb"], n["seat_tube_top"]), dot(v, axis)))
            best = min(best, math.dist(p, add(n["bb"], mul(axis, along))))
    assert reported == pytest.approx(best, abs=0.06)


# ---- the path of a solved tube -----------------------------------------------------------


def test_path_of_matches_the_numbers():
    """path_of gives the tube's centre line from its dropout node to its far node."""
    frame = solved(chainstay_bend1_offset=20.0, fork_blade_bend1_offset=15.0,
                   fork_blade_bend2_offset=-15.0, front_dropout="plate")
    for name in ("chainstay_l", "chainstay_r", "fork_blade_l", "fork_blade_r"):
        t = tube(frame, name)
        path = path_of(frame.nodes, t)
        assert path.length == pytest.approx(frame.numbers[f"tube_length:{name}"], abs=1e-12)
        assert path.point_at(0.0) == pytest.approx(frame.nodes[t.end], abs=1e-9)
        assert path.point_at(path.length) == pytest.approx(frame.nodes[t.start], abs=1e-9)
    left, right = (path_of(frame.nodes, tube(frame, f"chainstay_{s}")) for s in "lr")
    for f in (0.1, 0.5, 0.9):
        p, q = left.point_at(f * left.length), right.point_at(f * right.length)
        assert q == pytest.approx((p[0], -p[1], p[2]), abs=1e-9)
