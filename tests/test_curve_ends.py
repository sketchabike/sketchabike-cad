# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""End features of a bent tube follow its end legs, not the chord (curves plan, Task 3; PRD
FR-5, FR-5a, FR-11). The legs are computed here from the bend point itself (the straight line
from a dropout node to P1, and from P1 to the far node), never from the code under test;
every plane is checked by its equation: it contains its node and is normal to the end leg.
"""

import math

import pytest

from sabcad.dropouts import (TANG_DISTANCE, hidden_limit, plate_mid, tang_radius,
                               tube_end)
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.stay_tops import cap_normal
from sabcad.tapers import od_at_node
from sabcad_3d.solids import part_solids

pytestmark = pytest.mark.pythonscad


def sub(p, q):
    return tuple(x - y for x, y in zip(p, q))


def add(p, q):
    return tuple(x + y for x, y in zip(p, q))


def mul(v, k):
    return tuple(x * k for x in v)


def dot(u, v):
    return sum(x * y for x, y in zip(u, v))


def unit(v):
    n = math.sqrt(dot(v, v))
    return tuple(x / n for x in v)


def tube(frame, name):
    return next(t for t in frame.tubes if t.name == name)


def vals(**changes):
    return dict(straight_defaults(), **changes)


def single_bend_legs(frame, name, pos, offset, plane_dir):
    """(leg at the dropout end, leg at the far end) of the tube with one bend point at `pos`
    from its dropout node, displaced `offset` along `plane_dir`: both pointing along the
    tube's travel, dropout node to far node. Straight lines through the bend point."""
    t = tube(frame, name)
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    c = unit(sub(b, a))
    p = add(add(a, mul(c, pos)), mul(plane_dir(c), offset))
    return unit(sub(p, a)), unit(sub(b, p))


def plan_out(c):
    """A left stay's plane 0: horizontal, perpendicular to the chord, toward +y."""
    h = math.hypot(c[0], c[1])
    out = (-c[1] / h, c[0] / h, 0.0)
    return out if out[1] > 0 else mul(out, -1)


def side_up(c):
    """A stay's plane 90: in the vertical plane through the chord, perpendicular to it, up."""
    k = dot((0.0, 0.0, 1.0), c)
    return unit(sub((0.0, 0.0, 1.0), mul(c, k)))


def blade_up(frame):
    """A blade's plane 90: away from the steering axis, in the fork's plane."""
    bottom, top = frame.nodes["crown_race"], frame.nodes["head_tube_top"]
    ax = unit(sub(top, bottom))
    rake = (ax[2], 0.0, -ax[0])  # perpendicular to the steering axis, forward

    def up(c):
        return unit(sub(rake, mul(c, dot(rake, c))))
    return up


def angle_deg(u, v):
    return math.degrees(math.acos(max(-1.0, min(1.0, dot(u, v)))))


def mesh_points(solid):
    return solid.mesh()[0]


def plane_stats(points, origin, normal):
    """(smallest signed distance of any point from the plane through `origin` with unit
    `normal`, how many points are within 1e-5 of it)."""
    dist = [dot(sub(p, origin), normal) for p in points]
    return min(dist), sum(1 for d in dist if abs(d) < 1e-5)


BENDS = {
    "chainstay": ("chainstay_l", plan_out, 0.0, 150.0, 35.0),
    "seat_stay": ("seat_stay_l", side_up, 90.0, 250.0, 30.0),
    "fork_blade": ("fork_blade_l", None, 90.0, 60.0, 12.0),
}


def bent(base, **extra):
    """Values bending `base` once, at its first bend point, with the default radius."""
    name, _, plane, pos, offset = BENDS[base]
    return vals(**{f"{base}_bend1_pos": pos, f"{base}_bend1_offset": offset,
                   f"{base}_bend1_plane": plane}, **extra)


def legs_of(base, frame):
    name, up, _, pos, offset = BENDS[base]
    return single_bend_legs(frame, name, pos, offset, up or blade_up(frame))


# ---- the cap plane's normal --------------------------------------------------------------


@pytest.mark.parametrize("angle", [-30.0, 0.0, 20.0, 55.0])
@pytest.mark.parametrize("leg", [(0.5, 0.1, -0.8), (0.9, 0.0, -0.3), (-0.2, -0.7, 0.4)])
def test_cap_normal_is_the_leg_turned_in_its_vertical_plane(leg, angle):
    """FR-5a: the cap plane's normal is the leg, turned by the cap angle in the vertical
    plane holding the leg, toward level when positive. Expected: sin(a) X + cos(a) leg,
    X the downward perpendicular to the leg in that plane."""
    leg = unit(leg)
    down = unit(sub(mul(leg, leg[2]), (0.0, 0.0, 1.0)))  # -(z - (z.leg) leg), normalized
    a = math.radians(angle)
    want = add(mul(down, math.sin(a)), mul(leg, math.cos(a)))
    assert cap_normal(leg, angle) == pytest.approx(want, abs=1e-12)


# ---- the tang -----------------------------------------------------------------------------


@pytest.mark.parametrize("base", ["chainstay", "seat_stay", "fork_blade"])
def test_tube_end_is_on_the_end_leg(base):
    """FR-11: the tube stops at its dropout node + the tang distance along the end leg
    (the line to the first bend point), not along the chord."""
    frame = solve(bent(base))
    name = BENDS[base][0]
    node = frame.nodes[tube(frame, name).end]
    leg, _ = legs_of(base, frame)
    want = add(node, mul(leg, TANG_DISTANCE[base]))
    assert tube_end(frame, name) == pytest.approx(want, abs=1e-9)
    chord = unit(sub(frame.nodes[tube(frame, name).start], node))
    assert angle_deg(leg, chord) > 2.0  # the bend is a real one: the chord would differ


@pytest.mark.parametrize("base", ["chainstay", "seat_stay", "fork_blade"])
def test_tang_radius_uses_the_leg(base):
    """FR-11: the radius that keeps the plate's section inside the tube depends on the tube's
    inclination to the plate, which is the end leg's."""
    values = bent(base)
    frame = solve(values)
    name = BENDS[base][0]
    end = "front" if base == "fork_blade" else "rear"
    old, thick = values[f"{end}_old"], values["dropout_thickness"]
    leg, _ = legs_of(base, frame)
    t = tube(frame, name)
    where = add(frame.nodes[t.end], mul(leg, TANG_DISTANCE[base]))
    offset = abs(abs(where[1]) - plate_mid(old, thick))
    od = od_at_node(frame, t, t.end)  # the profile where the tube stops (the default tapers)
    want = max(2.0, min(0.35 * od, hidden_limit(od, offset, thick, abs(leg[1]))))
    assert tang_radius(frame, name, old=old, thickness=thick) == pytest.approx(want, abs=1e-9)


def test_fork_numbers_unchanged_by_a_side_bend():
    """Review Focus 4: a blade bent in the side plane (the classic rake bend) changes no
    node and no number but its own tube length; the axle-to-crown distance, the rake and
    the trail are the straight fork's."""
    straight = solve(vals())
    raked = solve(bent("fork_blade"))
    assert raked.nodes == straight.nodes
    changed = {k for k in straight.numbers if raked.numbers[k] != straight.numbers[k]}
    assert changed == {"tube_length:fork_blade_l", "tube_length:fork_blade_r"}
    for side in "lr":
        a = raked.nodes[f"fork_crown_{side}"]
        b = raked.nodes[f"fork_dropout_{side}"]
        assert math.dist(a, b) == pytest.approx(raked.numbers[f"chord_length:fork_blade_{side}"])


# ---- the 3D end planes ---------------------------------------------------------------------


def stay_cap_plane(angle, leg):
    """The seat stay's cap plane normal for cap angle `angle`: the oracle of FR-5a, built
    here (see test_cap_normal_is_the_leg_turned_in_its_vertical_plane)."""
    down = unit(sub(mul(leg, leg[2]), (0.0, 0.0, 1.0)))
    a = math.radians(angle)
    return add(mul(down, math.sin(a)), mul(leg, math.cos(a)))


@pytest.mark.parametrize("angle", [0.0, 20.0, -15.0])
def test_capped_top_plane_is_normal_to_the_end_leg(angle):
    """FR-5a: a bent seat stay's cap plane contains its top node and is normal to the end
    leg there, turned by the cap angle. Everything of the stay lies on its side of it, and
    the cap face (several vertices) lies in it."""
    values = bent("seat_stay", ss_top_style="capped", ss_cap_angle=angle)
    frame = solve(values)
    node = frame.nodes["ss_top_l"]
    _, far_leg = legs_of("seat_stay", frame)
    leg_into_tube = mul(far_leg, -1)  # the top node's leg, pointing down the stay
    n = stay_cap_plane(angle, leg_into_tube)
    smallest, on_plane = plane_stats(mesh_points(part_solids(frame, values)["seat_stay_l"]),
                                     node, n)
    assert smallest > -1e-5
    assert on_plane >= 8


def test_butted_top_plane_is_square_to_the_end_leg():
    """FR-5a: a butted bent seat stay is square to its end leg at the top node, whatever
    the cap angle."""
    values = bent("seat_stay", ss_top_style="butted", ss_cap_angle=25.0, ss_overlap=4.0)
    frame = solve(values)
    node = frame.nodes["ss_top_l"]
    _, far_leg = legs_of("seat_stay", frame)
    smallest, on_plane = plane_stats(mesh_points(part_solids(frame, values)["seat_stay_l"]),
                                     node, mul(far_leg, -1))
    assert smallest > -1e-5
    assert on_plane >= 8


@pytest.mark.parametrize("base", ["chainstay", "seat_stay", "fork_blade"])
def test_tube_end_at_the_tang_is_normal_to_the_end_leg(base):
    """FR-11: the tube ends square to its end leg, in a plane through the tang point."""
    values = bent(base)
    frame = solve(values)
    name = BENDS[base][0]
    leg, _ = legs_of(base, frame)
    where = tube_end(frame, name)
    # the plane through the tang point, normal to the leg, with the tube on the far node's side
    smallest, on_plane = plane_stats(mesh_points(part_solids(frame, values)[name]),
                                     where, leg)
    assert smallest > -1e-5
    assert on_plane >= 8


def test_chainstay_is_clear_of_the_bb_shell_with_a_bend_near_it():
    """Review Focus 3: a plan-plane bend 80 mm from the BB (a tire-clearance kink), with a
    miter at the shell: no vertex of the chainstay is inside the shell's cylinder (to the
    faceting tolerance)."""
    chord = solve(vals()).numbers["chord_length:chainstay_l"]
    values = vals(chainstay_bend1_pos=chord - 80.0, chainstay_bend1_offset=12.0,
                  chainstay_bend1_radius=100.0)
    frame = solve(values)
    bb = frame.nodes["bb"]
    r = values["bb_shell_od"] / 2
    inside = [p for p in mesh_points(part_solids(frame, values)["chainstay_l"])
              if abs(p[1] - bb[1]) < values["bb_shell_width"] / 2
              and math.hypot(p[0] - bb[0], p[2] - bb[2]) < r - 0.5]
    assert inside == []


# ---- the BB shell joint and the inset --------------------------------------------------------


def test_inset_still_computes_with_a_bend_near_the_shell():
    """Review Focus 3: a plan bend 80 mm from the BB (a tire-clearance kink) solves, and moves
    no node: the chainstay spacing at the BB, derived from cs_inset_bb on the chord, is the
    straight chainstay's, so every number but the chainstay lengths is unchanged ("frame
    geometry never moves")."""
    straight = solve(vals())
    chord = straight.numbers["chord_length:chainstay_l"]
    frame = solve(vals(chainstay_bend1_pos=chord - 80.0, chainstay_bend1_offset=12.0,
                       chainstay_bend1_radius=100.0))
    assert frame.nodes == straight.nodes
    changed = {k for k in straight.numbers if frame.numbers[k] != straight.numbers[k]}
    assert changed == {"tube_length:chainstay_l", "tube_length:chainstay_r"}
