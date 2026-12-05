# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Wrap-around seat stays, core: the path, the inputs, the refusals and design-file format 7
(wrap-around plan, Task 1; PRD 5.2, FR-5, FR-5a, FR-13). Every expected value is a closed form
or a hand construction from the inputs (the seat tube's axis from the seat angle, the join's
tangent length from its turn, distances to the tubes by dense sampling), never read back from
the code under test. Where a limit is found by search, the search only locates it: the value at
the limit is then checked against a hand computation.
"""

import json
import math
from pathlib import Path

import pytest

from sabcad import design_io, params, tapers, wrap
from sabcad.curves import bend_axes
from sabcad.dropouts import TANG_DISTANCE
from sabcad.drawing.sheet import make_pdf
from sabcad.params import PARAMS, by_name
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.stay_tops import STYLES
from sabcad.tube_shape import Bend, centre_line
from sabcad.validate import check, validate

DATA = Path(__file__).parent / "data"
SEAT = math.radians(73.0)  # the default seat angle
UP = (-math.cos(SEAT), 0.0, math.sin(SEAT))  # up the seat tube, by hand
FORWARD = (math.sin(SEAT), 0.0, math.cos(SEAT))  # square to it, in the side plane, forward
OFFSET = 60.0  # a seat_stay_offset the default wrap clears the top tube at


def vals(**changes):
    v = straight_defaults()
    v.update(ss_top_style="wraparound", seat_stay_offset=OFFSET)
    v.update(changes)
    return v


def solved(**changes):
    frame, problems = check(vals(**changes))
    assert not problems, [p.message for p in problems]
    return frame


def geometry(**changes):
    v = vals(**changes)
    return wrap.wrap_geometry(solve(v).nodes, v), v


def messages(problems):
    return [p.message for p in problems]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def mul(a, k):
    return tuple(x * k for x in a)


def unit(a):
    n = math.sqrt(dot(a, a))
    return tuple(x / n for x in a)


def samples(path, step=0.05):
    n = math.ceil(path.length / step)
    return [path.point_at(path.length * i / n) for i in range(n + 1)]


def centre_by_hand(offset=OFFSET, seat_tube_length=540.0, extension=20.0):
    """The ring's centre: the seat tube's top-tube joint (extension below the top), moved
    `offset` down the tube."""
    return mul(UP, seat_tube_length - extension - offset)


# ---- the inputs ----------------------------------------------------------------------------


def test_style_choice_and_label():
    """5.2: the style input gains the choice `wraparound`, labelled "Wrap-around"."""
    p = by_name("ss_top_style")
    assert STYLES == ("capped", "butted", "wraparound")
    assert p.choices == STYLES and p.choice_labels == ("Capped", "Butted", "Wrap-around")


def test_wrap_radius_input():
    """5.2: ss_wrap_radius, "Seat stay wrap join radius", mm, 10-200, default 30, step 0.01."""
    p = by_name("ss_wrap_radius")
    assert (p.label, p.unit, p.default, p.minimum, p.maximum, p.step, p.group) == (
        "Seat stay wrap join radius", "mm", 30.0, 10, 200, 0.01, "Rear triangle")
    assert params.GROUPS.index(p.group) == params.GROUPS.index("Rear triangle")


@pytest.mark.parametrize("radius, ok", [(9.99, False), (10.0, True), (200.0, True),
                                        (200.01, False)])
def test_wrap_radius_range(radius, ok):
    """5.2: the radius is 10-200 whatever the style (a capped design's too)."""
    v = dict(straight_defaults(), ss_wrap_radius=radius)
    assert (not [p for p in validate(v) if p.params == ("ss_wrap_radius",)]) == ok


# ---- the path: the ring --------------------------------------------------------------------


def test_ring_is_a_semicircle_about_the_seat_tube_axis():
    """The ring: every point is s / 2 = 14.3 mm from the seat tube's axis (the line through the
    BB along the seat angle), in the plane square to it through the stays' top nodes, from the
    left node through the front to the right one."""
    geo, _ = geometry()
    s = 28.6  # seat tube OD + seat stay OD - 2 overlap = 28.6 + 16 - 16
    centre = centre_by_hand()
    assert geo.centre == pytest.approx(centre, abs=1e-9)
    ring_start = geo.left_length
    for k in range(0, 181, 3):
        phi = math.radians(k)
        p = geo.path.point_at(ring_start + geo.ring.length * k / 180)
        rel = sub(p, centre)
        assert dot(rel, UP) == pytest.approx(0.0, abs=1e-9)  # in the plane square to the axis
        along = dot(p, UP)
        assert math.dist(p, mul(UP, along)) == pytest.approx(s / 2, abs=1e-9)
        # at angle phi round from the left node (+y) through the front: by hand
        want = add(centre, add(mul((0.0, 1.0, 0.0), s / 2 * math.cos(phi)),
                               mul(FORWARD, s / 2 * math.sin(phi))))
        assert p == pytest.approx(want, abs=1e-9)
    assert geo.ring.length == pytest.approx(math.pi * s / 2)


def test_ring_ends_at_the_top_nodes():
    """The ring's ends are the stays' top nodes L, and its middle is the front of the tube."""
    geo, v = geometry()
    nodes = solve(v).nodes
    start = geo.path.point_at(geo.left_length)
    end = geo.path.point_at(geo.left_length + geo.ring.length)
    assert start == pytest.approx(nodes["ss_top_l"], abs=1e-9)
    assert end == pytest.approx(nodes["ss_top_r"], abs=1e-9)
    middle = geo.path.point_at(geo.left_length + geo.ring.length / 2)
    assert middle == pytest.approx(add(centre_by_hand(), mul(FORWARD, 14.3)), abs=1e-9)


# ---- the path: the join --------------------------------------------------------------------


def test_join_tangent_length_by_hand():
    """The join's tangent length is rho tan(theta / 2): from the stay's last leg (the direction
    from the dropout node to the join's start) and the forward direction, by hand. The stay's
    line, run on by t, reaches the corner V = L - t forward, and the arc ends at L."""
    geo, v = geometry()
    nodes = solve(v).nodes
    a, top = nodes["ss_dropout_l"], nodes["ss_top_l"]
    start = geo.left_join.start
    d1 = unit(sub(start, a))
    theta = math.acos(dot(d1, FORWARD))
    t = 30.0 * math.tan(theta / 2)
    assert geo.tangent == pytest.approx(t, abs=1e-9) and geo.turn == pytest.approx(theta)
    corner = sub(top, mul(FORWARD, t))
    assert add(start, mul(d1, t)) == pytest.approx(corner, abs=1e-9)
    assert geo.corner == pytest.approx(corner, abs=1e-9)
    join = geo.left_join
    assert join.point_at(join.length) == pytest.approx(top, abs=1e-9)
    assert join.tangent_at(join.length) == pytest.approx(FORWARD, abs=1e-9)
    assert join.radius == 30.0 and join.angle == pytest.approx(theta)


def test_join_is_planar_and_tangent_to_both_sides():
    """A join is planar (its start, its end and the corner span the plane of the leg and
    `forward`), its centre is rho from the start along the inward normal and rho from the end."""
    geo, v = geometry()
    join = geo.left_join
    leg = unit(sub(join.start, solve(v).nodes["ss_dropout_l"]))
    assert join.start_dir == pytest.approx(leg, abs=1e-9)
    assert math.dist(join.centre, join.start) == pytest.approx(30.0, abs=1e-9)
    assert math.dist(join.centre, solve(v).nodes["ss_top_l"]) == pytest.approx(30.0, abs=1e-9)
    normal = unit((leg[1] * FORWARD[2] - leg[2] * FORWARD[1],
                   leg[2] * FORWARD[0] - leg[0] * FORWARD[2],
                   leg[0] * FORWARD[1] - leg[1] * FORWARD[0]))
    for k in range(0, 21):
        p = join.point_at(join.length * k / 20)
        assert dot(sub(p, join.start), normal) == pytest.approx(0.0, abs=1e-9)


def test_design_numbers_at_the_defaults():
    """The design's feasibility figures at the defaults (offset 25): the turn into the ring
    39.7 degrees, t = 10.8 mm for rho = 30, V's centre 17.9 mm from the axis against 14.3
    needed. They aim the stay at L; the stay aims at V, so the construction's own turn is
    about a degree larger (40.6), t 11.1 and V 18.1: within a degree and half a millimetre."""
    v = dict(straight_defaults(), ss_top_style="wraparound", seat_stay_offset=25.0)  # solve only
    nodes = solve(v).nodes
    a, top = nodes["ss_dropout_l"], nodes["ss_top_l"]
    theta_l = math.acos(dot(unit(sub(top, a)), FORWARD))
    assert math.degrees(theta_l) == pytest.approx(39.7, abs=0.05)
    assert 30 * math.tan(theta_l / 2) == pytest.approx(10.8, abs=0.05)
    assert math.hypot(14.3, 30 * math.tan(theta_l / 2)) == pytest.approx(17.9, abs=0.05)
    geo = wrap.wrap_geometry(nodes, v)
    assert math.degrees(geo.turn) == pytest.approx(39.7, abs=1.0)
    assert geo.tangent == pytest.approx(10.8, abs=0.5)
    # V's centre from the axis: sqrt((s/2)^2 + t^2), the corner being t from L along forward
    from_axis = math.dist(geo.corner, mul(UP, dot(geo.corner, UP)))
    assert from_axis == pytest.approx(math.hypot(14.3, geo.tangent), abs=1e-9)
    assert from_axis > 14.3 + 8 - v["ss_overlap"]  # needed: R_st + r_ss - overlap


def test_corner_is_a_fixed_point():
    """The stay aims at V, and V depends on the stay's direction: the corner found satisfies
    V = L - rho tan(theta / 2) forward for the theta of the line from the dropout node to V
    itself, to 1e-9 (a check of the iteration's end, not its steps)."""
    geo, v = geometry()
    nodes = solve(v).nodes
    d1 = unit(sub(geo.corner, nodes["ss_dropout_l"]))
    theta = math.acos(dot(d1, FORWARD))
    assert sub(nodes["ss_top_l"], mul(FORWARD, 30.0 * math.tan(theta / 2))) \
        == pytest.approx(geo.corner, abs=1e-9)


# ---- the path: continuity and length -------------------------------------------------------


def _joints(path):
    """(end of a piece, start of the next, end tangent, next start tangent) for each joint."""
    for p, q in zip(path.pieces, path.pieces[1:]):
        yield p.point_at(p.length), q.point_at(0.0), p.tangent_at(p.length), q.tangent_at(0.0)


@pytest.mark.parametrize("changes", [
    {},
    {"seat_stay_bend1_offset": 12.0, "seat_stay_bend2_offset": -9.0},
    {"ss_wrap_radius": 90.0, "seat_stay_bend1_offset": 10.0, "seat_stay_bend1_radius": 80.0},
], ids=["straight", "two-bends", "wide-join-one-bend"])
def test_path_is_g1_everywhere(changes):
    """G1 at every joint (position and direction), and no jump along the sampled path."""
    geo, _ = geometry(**changes)
    for end, start, t_end, t_start in _joints(geo.path):
        assert end == pytest.approx(start, abs=1e-9)
        assert t_end == pytest.approx(t_start, abs=1e-9)
    pts = samples(geo.path, step=0.5)
    assert max(math.dist(p, q) for p, q in zip(pts, pts[1:])) < 0.5 + 1e-6
    # the tangent turns smoothly: no step above the arc's own rate (1 / radius per mm,
    # the tightest being the ring's, 1 / 14.3)
    step = 0.25
    n = math.ceil(geo.path.length / step)
    ts = [geo.path.tangent_at(geo.path.length * i / n) for i in range(n + 1)]
    turns = [math.acos(max(-1.0, min(1.0, dot(a, b)))) for a, b in zip(ts, ts[1:])]
    assert max(turns) < (geo.path.length / n) / 14.3 + 1e-6


def test_path_is_symmetric_and_ends_at_the_dropouts():
    """The path runs dropout node to dropout node, and mirrors in the centre plane."""
    geo, v = geometry()
    nodes = solve(v).nodes
    path = geo.path
    assert path.point_at(0.0) == pytest.approx(nodes["ss_dropout_l"], abs=1e-9)
    assert path.point_at(path.length) == pytest.approx(nodes["ss_dropout_r"], abs=1e-9)
    for k in range(0, 101):
        s = path.length * k / 100
        x, y, z = path.point_at(s)
        assert path.point_at(path.length - s) == pytest.approx((x, -y, z), abs=1e-9)


def test_developed_length_is_the_pieces_summed_by_hand():
    """Length = the two straight legs (dropout node to V, less t) + rho theta for each join
    + pi s / 2, from the nodes and the inputs by hand; and tube_length:seat_stay_l / _r is it
    (one tube, both sides)."""
    frame = solved()
    geo = wrap.wrap_geometry(frame.nodes, vals())
    leg = math.dist(frame.nodes["ss_dropout_l"], geo.corner) - geo.tangent
    want = 2 * leg + 2 * 30.0 * geo.turn + math.pi * 28.6 / 2
    assert geo.path.length == pytest.approx(want, abs=1e-9)
    assert frame.numbers["tube_length:seat_stay_l"] == pytest.approx(want, abs=1e-9)
    assert frame.numbers["tube_length:seat_stay_r"] == pytest.approx(want, abs=1e-9)
    assert geo.left_length == pytest.approx(leg + 30.0 * geo.turn, abs=1e-9)


def test_developed_length_with_bends_below_the_join():
    """Review focus 1: with bends, the path is the bent stay to V (built here by curves'
    own centre line from the dropout node to V, with the bends' axes), then the join, the
    ring and the mirror: the length is that stay less t, plus rho theta, doubled, plus
    pi s / 2."""
    changes = {"seat_stay_bend1_offset": 12.0, "seat_stay_bend2_offset": -9.0}
    frame = solved(**changes)
    v = vals(**changes)
    geo = wrap.wrap_geometry(frame.nodes, v)
    a, corner = frame.nodes["ss_dropout_l"], geo.corner
    out, up = bend_axes(a, corner, side=1)
    bends = [Bend(v["seat_stay_bend1_pos"], 12.0, 0.0, 150.0),
             Bend(v["seat_stay_bend2_pos"], -9.0, 0.0, 150.0)]
    stay = centre_line(a, corner, bends, out, up)
    want = 2 * (stay.length - geo.tangent + 30.0 * geo.turn) + math.pi * 28.6 / 2
    assert geo.path.length == pytest.approx(want, abs=1e-9)
    assert frame.numbers["tube_length:seat_stay_l"] == pytest.approx(want, abs=1e-9)
    # the stay's end leg is the join's leg, tangent to the arc
    assert geo.left_join.start_dir == pytest.approx(stay.end_tangent, abs=1e-9)
    # the bends are below the join: every bend arc of the stay ends before the join starts
    assert geo.last_leg >= geo.tangent - 1e-9


def test_a_wrap_has_no_tip_number():
    """FR-5a: seat_stay_tip is not defined for a wrap, so it is absent; the other numbers
    are there, and the spacing at the top is s."""
    frame = solved()
    assert "seat_stay_tip" not in frame.numbers
    assert frame.numbers["ss_spacing_top"] == pytest.approx(28.6)
    assert frame.numbers["ss_overlap"] == 8.0
    assert frame.numbers["chord_length:seat_stay_l"] == pytest.approx(
        math.dist(frame.nodes["ss_dropout_l"], frame.nodes["ss_top_l"]))


def test_stay_nodes_do_not_move():
    """The node L and seat_stay_offset keep their meaning: a wrap's top nodes are a capped
    design's, whatever the style."""
    wrapped, capped = solve(vals()), solve(vals(ss_top_style="capped"))
    assert wrapped.nodes == capped.nodes


def test_plate_dropouts_start_at_the_nodes():
    """Review focus 4: with plate dropouts the stays start at their nodes: the path's ends
    are the dropout nodes, and a join may start nearer them than a tang would allow."""
    frame = solved(rear_dropout="plate")
    path = wrap.wrap_path(frame.nodes, vals(rear_dropout="plate"))
    assert path.point_at(0.0) == pytest.approx(frame.nodes["ss_dropout_l"], abs=1e-9)


# ---- tapers --------------------------------------------------------------------------------


def test_ring_is_at_the_large_od_of_a_tapered_stay():
    """Review focus 2: each side tapers from its own dropout end (12.5 to 16 over 300 mm) and
    the ring is at 16: the taper has ended before the ring starts."""
    frame = solved()
    geo = wrap.wrap_geometry(frame.nodes, vals())
    left = next(t for t in frame.tubes if t.name == "seat_stay_l")
    assert left.taper_node == left.end and left.taper_od == 12.5 and left.od == 16.0
    total = geo.path.length
    assert geo.left_length > left.taper_offset + left.taper_length
    for s in (geo.left_length, geo.left_length + geo.ring.length / 2, total - geo.left_length):
        assert tapers.od_along(left, min(s, total - s), total) == 16.0
    # from its own dropout end: the mirror's profile is the same at the same distance
    assert tapers.od_along(left, 0.0, total) == pytest.approx(12.5 + (16 - 12.5) * 0 / 300, abs=1e-9)
    assert frame.numbers["ss_spacing_top"] == pytest.approx(28.6)  # the large OD, not 12.5


def test_taper_must_end_before_the_ring():
    """A taper longer than the stay's length from its physical end (the tang) to the ring's
    start is refused (the ring is at the large OD), just inside and just outside. The limit
    by hand: the stay's developed length to L less the tang distance."""
    geo, v = geometry()
    limit = geo.left_length - TANG_DISTANCE["seat_stay"]
    for length, ok in ((limit - 0.05, True), (limit + 0.05, False)):
        frame, problems = check(vals(seat_stay_taper_length=round(length, 2)))
        taper = [p for p in problems if p.params == ("seat_stay_taper_length",)]
        assert (frame is not None) == ok and bool(taper) == (not ok), messages(problems)


def test_taper_at_the_top_is_refused():
    """The ring is at the large OD, so a wrap does not taper at its top end; named with the
    style first. A straight stay with that end chosen is not tapered, and is fine."""
    frame, problems = check(vals(seat_stay_taper_end="top"))  # the default 12.5 over 300 mm
    assert frame is None
    assert problems[0].params == ("ss_top_style", "seat_stay_taper_end", "seat_stay_taper_od",
                                  "seat_stay_taper_length")
    assert "top end" in problems[0].message
    # not tapered (length 0, or the end diameter equal to the stay's): nothing to refuse
    assert check(vals(seat_stay_taper_end="top", seat_stay_taper_length=0.0))[0] is not None
    assert check(vals(seat_stay_taper_end="top", seat_stay_taper_od=16.0))[0] is not None
    # a capped stay may taper at its top end, as before
    assert check(dict(straight_defaults(), seat_stay_taper_end="top"))[0] is not None


# ---- refusals ------------------------------------------------------------------------------


def test_hellenic_refused():
    """FR-5: a wrap-around on a Hellenic layout, naming the style input first."""
    problems = validate(vals(layout="hellenic"))
    wrap_problems = [p for p in problems if p.params == ("ss_top_style", "layout")]
    assert len(wrap_problems) == 1 and "diamond" in wrap_problems[0].message
    assert wrap_problems[0].message.endswith("(ss_top_style, layout).")
    frame, found = check(vals(layout="hellenic"))
    assert frame is None and wrap_problems[0] in found
    # not a Hellenic fault of other styles
    assert not [p for p in validate(vals(layout="hellenic", ss_top_style="butted"))
                if "ss_top_style" in p.params]
    with pytest.raises(Exception, match="diamond"):
        solve(vals(layout="hellenic"))


@pytest.mark.parametrize("radius, refused", [(15.99, True), (16.0, False)])
def test_join_radius_at_least_the_stay_od(radius, refused):
    """FR-5: ss_wrap_radius below 1x seat_stay_od (16 mm) is refused; 1x is fine."""
    problems = validate(vals(ss_wrap_radius=radius))
    found = [p for p in problems if "ss_wrap_radius" in p.params]
    assert bool(found) == refused
    if refused:
        assert found[0].params == ("ss_top_style", "ss_wrap_radius", "seat_stay_od")
        assert "16 mm" in found[0].message


def test_join_radius_limit_follows_the_stay_od():
    """The limit is the stay's own OD: a 20 mm stay needs 20 mm."""
    assert validate(vals(seat_stay_od=20.0, ss_wrap_radius=19.99))
    assert not [p for p in validate(vals(seat_stay_od=20.0, ss_wrap_radius=20.0))
                if "ss_wrap_radius" in p.params]


def test_join_radius_ignored_by_other_styles():
    """A capped or butted design is not refused for a small join radius."""
    for style in ("capped", "butted"):
        assert not validate(dict(straight_defaults(), ss_top_style=style, ss_wrap_radius=10.0))


def _edge(accepted, lo, hi, tol=1e-5):
    """The limit between an accepted value and a refused one, found by bisection between `lo`
    and `hi` (one accepted, the other not): (the accepted end, the refused end), tol apart."""
    assert accepted(lo) != accepted(hi)
    good, bad = (lo, hi) if accepted(lo) else (hi, lo)
    while abs(good - bad) > tol:
        mid = (good + bad) / 2
        good, bad = (mid, bad) if accepted(mid) else (good, mid)
    return good, bad


def _surface_gap_to_tube(path, a, b, tube_od, stay_od=16.0):
    """The least distance between the path's surface and the surface of the tube on the
    segment a-b, by dense sampling: each sample's distance to the segment, less the radii."""
    best = math.inf
    ab = sub(b, a)
    for p in samples(path, step=0.05):
        t = max(0.0, min(1.0, dot(sub(p, a), ab) / dot(ab, ab)))
        best = min(best, math.dist(p, add(a, mul(ab, t))))
    return best - (tube_od + stay_od) / 2


def _clear(**changes):
    """check() with a wrap and these changes: whether it has no problem with `needle`."""
    return check(vals(**changes))


def _oracle_gap(offset):
    """The surface distance of the wrap to the top tube at this offset, by the dense-sampling
    oracle (not the validator)."""
    v = vals(seat_stay_offset=offset)
    frame = solve(v)
    return _surface_gap_to_tube(wrap.wrap_path(frame.nodes, v), frame.nodes["st_tt"],
                                frame.nodes["tt_ht"], 28.6)


def _offset_with_gap(target):
    """The seat_stay_offset at which the oracle's surface distance to the top tube is `target`
    (the distance grows with the offset), by bisection on the oracle."""
    lo, hi = 20.0, 60.0
    assert _oracle_gap(lo) < target < _oracle_gap(hi)
    while hi - lo > 1e-7:
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _oracle_gap(mid) < target else (lo, mid)
    return (lo + hi) / 2


@pytest.mark.parametrize("gap", [0.0, 0.5])
def test_wrap_may_touch_the_top_tube(gap):
    """FR-5: a wrap touching the top tube (surface distance 0) or nearer than 1 mm (0.5) is
    accepted; the offsets are found by the oracle."""
    offset = _offset_with_gap(gap + 0.003)  # a hair clear, for the oracle's own sampling slack
    assert _oracle_gap(offset) == pytest.approx(gap, abs=0.01)
    frame, problems = check(vals(seat_stay_offset=offset))
    assert frame is not None, messages(problems)


def test_wrap_cutting_into_the_top_tube_is_refused():
    """FR-5: cutting in (surface distance -0.1 mm by the oracle) is refused, naming the style
    input first and saying it cuts into the top tube."""
    offset = _offset_with_gap(-0.1)
    assert _oracle_gap(offset) == pytest.approx(-0.1, abs=0.01)
    frame, problems = check(vals(seat_stay_offset=offset))
    assert frame is None
    found = [p for p in problems if "top tube" in p.message]
    assert len(found) == 1 and found[0].params[0] == "ss_top_style"
    assert {"seat_stay_offset", "top_tube_od", "ss_wrap_radius"} <= set(found[0].params)
    assert "cuts into the top tube by 0.1 mm" in found[0].message


def test_down_tube_clearance_limit():
    """FR-5: the same for the down tube: with a seat tube so short that the ring can be taken
    down to the BB. The limit in seat_stay_offset located by search; at the limit the surface
    distance to the down tube, by dense sampling, is 1 mm."""
    base = {"seat_tube_length": 330.0}  # ctc 310: offset 300 leaves the ring 10 mm up the tube

    def accepted(offset):
        frame, problems = check(vals(**base, seat_stay_offset=offset))
        # Near the BB the shell's own 1 mm clearance (the seat stay offset's limit) also speaks.
        assert all("down tube" in p.message or "BB shell" in p.message
                   for p in problems), messages(problems)
        return frame is not None
    good, bad = _edge(accepted, 200.0, 300.0)  # accepted up to `good`
    v = vals(**base, seat_stay_offset=good)
    frame = solve(v)
    gap = _surface_gap_to_tube(wrap.wrap_path(frame.nodes, v), frame.nodes["bb"],
                               frame.nodes["dt_ht"], 31.8)
    assert gap == pytest.approx(1.0, abs=0.01)
    limit = (good + bad) / 2
    inside, problems = check(vals(**base, seat_stay_offset=round(limit - 0.01, 2)))
    assert inside is not None, messages(problems)
    outside, problems = check(vals(**base, seat_stay_offset=round(limit + 0.01, 2)))
    assert outside is None
    assert "down tube" in messages(problems)[0] and problems[0].params[0] == "ss_top_style"
    assert "down_tube_od" in problems[0].params


def test_join_must_fit_before_the_last_bend():
    """FR-5: the join's tangent length does not fit before the last bend: located in the bend's
    position; at the limit the last straight leg (from the bend arc's end to V) equals t, from
    the pieces by hand: both are lengths along the path."""
    base = {"seat_stay_bend1_offset": 5.0, "seat_stay_bend1_radius": 20.0,
            "ss_wrap_radius": 100.0}

    def accepted(pos):
        frame, problems = check(vals(**base, seat_stay_bend1_pos=pos))
        assert all("does not fit" in p.message for p in problems), messages(problems)
        return frame is not None
    limit, _ = _edge(accepted, 300.0, 400.0)  # accepted up to the limit
    v = vals(**base, seat_stay_bend1_pos=limit)
    frame = solve(v)
    geo = wrap.wrap_geometry(frame.nodes, v)
    arcs = [p for p in geo.stay.pieces if hasattr(p, "angle")]
    last_leg = math.dist(arcs[-1].end, geo.corner)  # from the bend arc's end to V
    theta = math.acos(dot(unit(sub(geo.corner, arcs[-1].end)), FORWARD))
    assert last_leg == pytest.approx(100.0 * math.tan(theta / 2), abs=1e-3)
    frame, problems = check(vals(**base, seat_stay_bend1_pos=round(limit - 0.02, 2)))
    assert frame is not None, messages(problems)
    frame, problems = check(vals(**base, seat_stay_bend1_pos=round(limit + 0.02, 2)))
    assert frame is None
    found = [p for p in problems if "join does not fit" in p.message]
    assert len(found) == 1 and found[0].params[:2] == ("ss_top_style", "ss_wrap_radius")
    assert "seat_stay_bend1_pos" in found[0].params and "seat_stay_bend1_radius" in found[0].params


def test_join_must_fit_before_the_dropout_tang():
    """FR-5, FR-11: with no bend, the join may not start within the tang distance + 1 mm of the
    dropout node (as the first arc of a bent stay may not, F3): located in ss_wrap_radius; at the
    limit the join's start is 31 mm from the node, by hand from the nodes."""
    base = {"chainstay_length": 200.0, "seat_tube_length": 300.0,
            "seat_stay_taper_length": 0.0, "chainstay_taper_length": 0.0}

    def accepted(radius):
        frame, problems = check(vals(**base, ss_wrap_radius=radius))
        assert all("tang" in p.message or "does not fit" in p.message for p in problems), \
            messages(problems)
        return frame is not None
    limit, _ = _edge(accepted, 100.0, 170.0, tol=1e-6)  # accepted up to the limit
    v = vals(**base, ss_wrap_radius=limit)
    nodes = solve(v).nodes
    geo = wrap.wrap_geometry(nodes, v)
    start = math.dist(nodes["ss_dropout_l"], geo.left_join.start)
    assert start == pytest.approx(TANG_DISTANCE["seat_stay"] + 1.0, abs=1e-4)
    frame, problems = check(vals(**base, ss_wrap_radius=round(limit - 0.02, 2)))
    assert frame is not None, messages(problems)
    frame, problems = check(vals(**base, ss_wrap_radius=round(limit + 0.02, 2)))
    assert frame is None
    assert problems[0].params[0] == "rear_dropout" and "ss_wrap_radius" in problems[0].params
    assert "tang" in problems[0].message
    # a plate dropout has no tang: the same radius is fine there
    frame, problems = check(vals(**base, rear_dropout="plate",
                                 ss_wrap_radius=round(limit + 0.02, 2)))
    assert frame is not None, messages(problems)


def test_ring_needs_a_radius():
    """FR-5: V's centre is measured against R_st + r_ss - overlap = s / 2; with s at or below 0
    the ring has no radius and the corner no place. ss_overlap 22.29 (s = 0.02) is
    accepted; 22.30 (s = 0), refused, naming the style input first."""
    # s = 28.6 + 16 - 2 overlap
    frame, problems = check(vals(ss_overlap=22.29))
    assert frame is not None, messages(problems)
    assert frame.numbers["ss_spacing_top"] == pytest.approx(0.02, abs=1e-9)
    frame, problems = check(vals(ss_overlap=22.3))
    assert frame is None and problems[0].params[0] == "ss_top_style"
    assert "ring has no radius" in problems[0].message
    assert set(problems[0].params) >= {"ss_overlap", "seat_tube_od", "seat_stay_od"}


def test_corner_clearance_of_the_seat_tube_limit():
    """FR-5: V's centre closer to the seat tube's axis than R_st + r_ss - overlap is refused. At
    these inputs it cannot happen (V's centre is sqrt((s/2)^2 + t^2), never less than s/2 =
    R_st + r_ss - overlap), so the limit is tested against a fatter seat tube in the checked frame:
    the needed distance equals V's centre, 2 (centre + overlap - r_ss) = the seat tube's OD."""
    from dataclasses import replace

    from sabcad.validate import _wrap_problems
    v = vals()
    frame = solve(v)
    geo = wrap.wrap_geometry(frame.nodes, v)
    centre = math.hypot(14.3, geo.tangent)
    limit_od = 2 * (centre + v["ss_overlap"] - 8.0)

    def corner_problems(od):
        tubes = tuple(replace(t, od=od) if t.name == "seat_tube" else t for t in frame.tubes)
        return [p for p in _wrap_problems(v, replace(frame, tubes=tubes))
                if "join corner" in p.message]
    assert not corner_problems(limit_od - 0.02)
    found = corner_problems(limit_od + 0.02)
    assert len(found) == 1 and found[0].params[0] == "ss_top_style"
    assert not corner_problems(28.6)


def test_seat_tube_reach_limit():
    """FR-5: the join or a leg may not go into the seat tube by more than the designed overlap;
    tested as above, on a fatter seat tube in the checked frame. At the limit the path's least
    distance from the axis (dense samples, the ring aside) equals R_st + r_ss - overlap."""
    from dataclasses import replace

    from sabcad.validate import _wrap_problems
    v = vals()
    frame = solve(v)
    geo = wrap.wrap_geometry(frame.nodes, v)
    least = min(math.dist(p, mul(UP, dot(p, UP)))
                for p in samples(geo.path, 0.05)[: int(geo.left_length / 0.05)])
    assert least == pytest.approx(14.3, abs=2e-3)  # at L, the join's end: s / 2 (to the step)
    limit_od = 2 * (least + v["ss_overlap"] - 8.0)

    def reach_problems(od):
        tubes = tuple(replace(t, od=od) if t.name == "seat_tube" else t for t in frame.tubes)
        return [p for p in _wrap_problems(v, replace(frame, tubes=tubes))
                if "reach" in p.message]
    assert not reach_problems(limit_od - 0.05)
    found = reach_problems(limit_od + 0.05)
    assert len(found) == 1 and found[0].params[0] == "ss_top_style"


def test_bends_that_do_not_fit_are_refused_by_name():
    """A bend too near the stay's top end, as for a capped stay (FR-5): named by its position."""
    frame, problems = check(vals(seat_stay_bend1_offset=5.0, seat_stay_bend1_pos=440.0))
    assert frame is None and problems[0].params == ("seat_stay_bend1_pos",)


def test_a_valid_wrap_has_no_problem_and_no_clearance_warning():
    """The wrapped default (offset 60): valid; its warnings are those of the stay tops only."""
    frame = solved()
    assert not [w for w in frame.warnings if "bend" in w.message.lower()]
    assert not [w for w in frame.warnings if "cross" in w.message or "touch" in w.message]


# ---- format 7 ------------------------------------------------------------------------------


V6_KEYS = [p.name for p in PARAMS if p.name != "ss_wrap_radius"]


def _v6(**changes):
    """The values of a version-6 file: no wrap radius (format 7), no tyre width (format 8)."""
    values = {k: v for k, v in straight_defaults().items()
              if k not in ("ss_wrap_radius", "rear_tyre_width")}
    values.update(changes)
    return values


def test_wrap_radius_is_in_the_current_format():
    assert design_io.FORMAT_VERSION == 8  # 7 added the radius, 8 the tyre width
    assert json.loads(design_io.to_json(straight_defaults()))["format_version"] == 8
    assert json.loads(design_io.to_json(straight_defaults()))["values"]["ss_wrap_radius"] == 30.0


def test_v6_file_migrates_with_the_default_radius():
    """FR-13: a version-6 file gains ss_wrap_radius = 30 (and the tyre width, 25), keeps its own
    values, and saves as the current version."""
    v6 = _v6(seat_angle=72.5, seat_stay_bend1_offset=4.0, ss_top_style="butted")
    loaded = design_io.from_json(json.dumps({"format_version": 6, "values": v6}))
    assert loaded["ss_wrap_radius"] == 30.0
    assert loaded["rear_tyre_width"] == 25.0
    assert {k: v for k, v in loaded.items() if k not in ("ss_wrap_radius", "rear_tyre_width")} == v6
    assert json.loads(design_io.to_json(loaded))["format_version"] == 8


def test_v6_file_with_the_wrap_key_is_refused():
    """FR-13: a version-6 file cannot carry the key version 7 added."""
    with pytest.raises(design_io.DesignError) as err:
        design_io.from_json(json.dumps({"format_version": 6, "values": _v6(ss_wrap_radius=40.0)}))
    assert err.value.problems == ["ss_wrap_radius: unknown key"]


def test_v6_file_missing_another_key_is_still_reported():
    """The 6 to 7 step adds only ss_wrap_radius: a missing bend key stays missing."""
    values = _v6()
    del values["chainstay_bend1_offset"]
    with pytest.raises(design_io.DesignError) as err:
        design_io.from_json(json.dumps({"format_version": 6, "values": values}))
    assert err.value.problems == ["chainstay_bend1_offset: missing"]


def test_v4_and_v5_files_migrate_through_to_7():
    """FR-13: a version-4 file migrates 4 to 5, 5 to 6 and 6 to 7; so does a version-5 one."""
    taper_keys = {p.name for p in PARAMS if p.group == "Tapers"}
    bend_keys = {p.name for p in PARAMS if p.group == "Curves"}
    v4 = {k: v for k, v in _v6().items() if k not in taper_keys | bend_keys}
    v5 = {k: v for k, v in _v6().items() if k not in bend_keys}
    via4 = design_io.from_json(json.dumps({"format_version": 4, "values": v4}))
    via5 = design_io.from_json(json.dumps({"format_version": 5, "values": v5}))
    assert via4["ss_wrap_radius"] == via5["ss_wrap_radius"] == 30.0
    assert via5 == dict(straight_defaults(), rear_tyre_width=25.0)
    assert via4["ss_wrap_radius"] == 30.0 and via4["seat_stay_bend1_offset"] == 0.0
    for old, values in ((4, v4), (5, v5)):  # the wrap key is unknown to the older files
        with pytest.raises(design_io.DesignError) as err:
            design_io.from_json(json.dumps(
                {"format_version": old, "values": dict(values, ss_wrap_radius=30.0)}))
        assert "ss_wrap_radius: unknown key" in err.value.problems


def test_wrap_design_round_trips():
    values = vals(ss_wrap_radius=45.5, seat_stay_bend1_offset=7.0)
    assert design_io.from_json(design_io.to_json(values)) == values


# ---- straight invariance (capped and butted) -----------------------------------------------

BASELINE = json.loads((DATA / "top_style_numbers.json").read_text())


@pytest.mark.parametrize("key", sorted(BASELINE))
def test_capped_and_butted_numbers_are_unchanged(key):
    """Capped and butted designs, straight and bent, on both layouts, give exactly the numbers
    and warnings recorded before wrap-around existed (tests/data/top_style_numbers.json)."""
    layout, style, shape = key.split("-")
    # The recording was made at a seat stay offset of 25, then the default: pinned.
    v = dict(straight_defaults(), layout=layout, ss_top_style=style, seat_stay_offset=25.0,
             ss_cap_angle=12.5 if style == "capped" else 0.0)
    if shape == "bent":
        v.update(seat_stay_bend1_offset=9.0, seat_stay_bend2_offset=-6.0)
    frame, problems = check(v)
    assert not problems
    assert frame.numbers == BASELINE[key]["numbers"]
    assert [w.message for w in frame.warnings] == BASELINE[key]["warnings"]


@pytest.mark.parametrize("style", ["capped", "butted"])
@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_wrap_radius_changes_nothing_for_other_styles(style, layout):
    """The join radius belongs to the wrap only: a capped or butted design is the same frame
    and the same PDF bytes whatever it is."""
    a = dict(straight_defaults(), layout=layout, ss_top_style=style, ss_wrap_radius=30.0)
    b = dict(a, ss_wrap_radius=150.0)
    fa, fb = solve(a), solve(b)
    assert fa == fb
    assert check(a)[0] == check(b)[0]
    assert make_pdf(check(a)[0], a, "2026-12-04") == make_pdf(check(b)[0], b, "2026-12-04")
