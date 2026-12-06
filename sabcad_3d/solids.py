# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""PythonSCAD solids of a solved frame and the checked STL export (FR-8 to FR-12, FR-16).

The only module that imports pythonscad. Axes as PRD 5.1: x forward, y the rider's left,
z up; mm. Sizes not on the Frame (BB shell, dropout thickness) come from the validated
design values, as for the drawings.

Parts (each a separate solid, unioned as they are):
- every Frame tube (incl. head tube, fork blades, steerer): a cylinder of its OD from its
  start node to its end node, bored at OD - 2 wall (bore 1 mm past each end) when the
  wall is > 0. A tapered tube is a cone from its taper OD at its tapered end over its taper
  length, then a cylinder of its OD; its bore is the same shape (PRD 5.2). A bent stay or
  blade is a ring sweep of that profile along its center line instead (_sweep), its ends cut
  square to its end legs;
- miters (PRD 6.3, 3D conventions): each tube end in MITERS is cut by its receiver's outer
  solid, the receiver's own shape on its axis (a cylinder, or a cone and cylinder when it
  tapers), lengthened by the cut tube's length at both ends so it clears the joint. The cut is kept to the tube's half at
  that end, so the lengthened receiver never removes material elsewhere on the tube. The
  BB shell is a receiver along y through bb. Bores stay open. Head tube, steerer and stay ends at the dropouts are not cut;
- seat stay tops (STAY_TOPS, FR-5a), by ss_top_style:
  - capped: the stay is cut by the cap plane through its top node, square to the stay
    turned by ss_cap_angle toward level (tube_solid). Its bore stops one wall thickness
    short of that plane, so the part of the end not mitered into the receiver is a flat
    closed cap;
  - butted: the stay ends square at its top node, its bore open;
  either way the dropout end keeps its open bore;
  - wrap-around: the two stays are ONE tube, a single ring sweep along the whole wrap
    (_wrap_tube, under the left stay's name; the right stay has no part of its own). Each end
    is a dropout end as any stay's; there is no top, so no cap, butt cut or miter. Each side
    tapers from its own dropout end, so the ring is at the large diameter;
- bb_shell: solid cylinder of bb_shell_od, bb_shell_width long along y, centered on bb;
- crown (PRD 6.3): a flat bar, CROWN_HEIGHT along the steering axis with its top face at the
  crown race. In plan it is a stadium: the blade centers' spacing long, with semicircular ends
  of radius blade OD/2 + CROWN_WALL (the blade's OD at its crown end), centered on the blades,
  and a round boss about the steering axis of radius steerer OD/2 + CROWN_WALL (at its crown
  end). It is bored through by the steerer's OD (at its crown end), and each blade enters a
  socket bore of the blade's largest OD inside it (sabcad.crown.socket_od), along the blade's
  end leg, from the crown's bottom face up to the
  socket floor, SOCKET_DEPTH above that face and square to the steering axis. The blade ends
  at that floor (it is cut by its plane), not mitered into the crown;
- dropout_rear_l/r, dropout_front_l/r: with the style "plate", axis-aligned plates
  PLATE_LENGTH (x) by dropout_thickness (y) by PLATE_HEIGHT (z), centered on the axle in x
  and z. With any other style, the plate of sabcad.dropouts' convex pieces minus its slot
  (and hanger eye), extruded dropout_thickness along y (dropout_solid), and each rear stay
  or fork blade ends square at its tang (tube_end), bore open, instead of at its node. Either
  way the inner faces are at y = +-O.L.D./2 (rear_old, front_old).
"""

import functools
import math
import operator
import tempfile
from pathlib import Path

from pythonscad import cube, cylinder, export, polygon, polyhedron

from sabcad.crown import CROWN_HEIGHT, CROWN_WALL, SOCKET_DEPTH, crown_ods, socket_od
from sabcad.curves import path_of
from sabcad.dropouts import (PLATE, PLATE_HEIGHT, PLATE_LENGTH, TANG_TUBES, Shape,
                               dropout_shape, plate_mid, shape_polygons, tube_end)
from sabcad.joints import MITERS
from sabcad.layouts import LAYOUTS
from sabcad.model import Frame, Vec3
from sabcad.outputs import write_checked
from sabcad.stay_tops import built_cap_angle, cap_normal, cap_offset
from sabcad.tapers import od_at_node
from sabcad.tube_shape import Path as CenterLine
from sabcad_3d.stl import check_stl

FN = 48  # facets per round section (divisible by 4: extents along the axes are exact)
BORE_OVERRUN = 1.0  # mm the bore runs past each tube end, for a clean open end
CUT_OVERRUN = 1.0  # mm a dropout cut-out runs past each face of the plate, for a clean cut
CAP_OVERRUN = 1.0  # mm a capped tube runs past its cap plane before the plane cuts it
# A bent tube is swept in rings across its center line: at the ends of each leg and at most
# this much turn apart round each arc. The chords of a 3 degree step sit (R + r) * 0.0003 mm
# inside the true arc, under 0.06 mm for the largest tube and tightest bend, the same order as
# the 48-facet round's own sag (r (1 - cos 3.75 deg) = 0.017 mm at r = 8). A typical 20 degree
# bend takes 7 rings, a 90 degree one 30.
SWEEP_STEP = math.radians(3.0)

# Tubes whose start (their top node) is a seat stay top, capped or butted (FR-5a).
STAY_TOPS = ("seat_stay_l", "seat_stay_r")


def _aim(solid, start: Vec3, end: Vec3):
    """`solid`, built along +z from the origin, turned to point from start to end."""
    dx, dy, dz = (e - s for s, e in zip(start, end))
    tilt = math.degrees(math.atan2(math.hypot(dx, dy), dz))
    heading = math.degrees(math.atan2(dy, dx))
    return solid.rotate([0, tilt, heading]).translate(list(start))


def _rod(start: Vec3, end: Vec3, d: float, beyond: float = 0.0):
    """Solid cylinder of diameter `d` along start -> end, running `beyond` past each end."""
    rod = cylinder(d=d, h=math.dist(start, end) + 2 * beyond, fn=FN)
    return _aim(rod.translate([0, 0, -beyond]), start, end)


# A tube's taper, as tube_solid and the receivers take it: (taper_at_start, taper_od,
# taper_length, taper_offset), or None for a straight tube.
Taper = tuple[bool, float, float, float]


def _taper_of(tube) -> Taper | None:
    """The `Tube`'s taper in the form tube_solid takes, None when it is straight."""
    if tube.taper_node is None:
        return None
    return (tube.taper_node == tube.start, tube.taper_od, tube.taper_length,
            tube.taper_offset)


def _sections(length: float, lo: float, hi: float, od: float, taper: Taper | None,
              trim: float = 0.0) -> list[tuple[float, float, float, float]]:
    """A tube's outer profile along its axis, z = 0 at its start and `length` at its end,
    from z = `lo` to `hi` (past the ends, they keep the end diameter): the pieces
    (z0, z1, d0, d1), each a cylinder or a cone, less `trim` from every diameter (twice the
    wall, for the bore). A taper reaches the physical end, which is `end`: a stay or blade
    that stops at its tang is built to it. Pieces of no height are dropped, and a taper
    longer than the tube stops at the tube's far end."""
    if taper is None or taper[2] <= 0 or math.isclose(taper[1], od, abs_tol=1e-9):
        return [(lo, hi, od - trim, od - trim)]
    at_start, taper_od, taper_length, _ = taper
    reach = min(taper_length, length)
    far_od = taper_od + (od - taper_od) * reach / taper_length
    if at_start:
        cuts = [(lo, 0.0, taper_od, taper_od), (0.0, reach, taper_od, far_od),
                (reach, hi, far_od, far_od)]
    else:
        cuts = [(lo, length - reach, far_od, far_od), (length - reach, length, far_od, taper_od),
                (length, hi, taper_od, taper_od)]
    return [(z0, z1, d0 - trim, d1 - trim) for z0, z1, d0, d1 in cuts if z1 - z0 > 1e-9]


def _lathe(sections):
    """The union of the cylinders and cones `sections` lists, built along +z."""
    pieces = []
    for z0, z1, d0, d1 in sections:
        if d0 == d1:
            piece = cylinder(d=d0, h=z1 - z0, fn=FN)
        else:
            piece = cylinder(h=z1 - z0, d1=d0, d2=d1, fn=FN)
        pieces.append(piece.translate([0, 0, z0]))
    return functools.reduce(operator.or_, pieces)


def cap_reach(od: float, cap_angle: float) -> float:
    """How far (mm, along the tube) a capped end reaches past its node: where the cap plane,
    turned by `cap_angle` degrees, meets the rim farthest out, (OD/2) tan|cap_angle|
    (sabcad.stay_tops.cap_offset). Raises ValueError for an angle of 90 degrees or more
    either way, which closes nothing."""
    return abs(cap_offset(od, cap_angle))


def _beyond_cap_plane(cap_angle: float, depth: float, size: float):
    """In a tube's own frame (built along +z from its start, before _aim): the half-space
    beyond the cap plane through the start, moved `depth` into the tube, within a cube of
    side `size` (enough to hold the tube). Square to the tube the plane is z = depth; it
    turns by `cap_angle` degrees about y."""
    cut = cube([size, size, size]).translate([-size / 2, -size / 2, depth - size])
    return cut.rotate([0, cap_angle, 0])


def _half_space(point: Vec3, normal: Vec3, size: float):
    """The half-space behind the plane through `point` with unit `normal` (the points p with
    (p - point) . normal < 0), within a cube of side `size` whose face lies in the plane."""
    cut = cube([size, size, size]).translate([-size / 2, -size / 2, -size])
    return _aim(cut, point, tuple(p + q for p, q in zip(point, normal)))


def _tilt_reach(od: float, normal: Vec3, axis: Vec3) -> float:
    """How far (mm) along a tube's `axis` a plane with unit `normal` reaches past its node, at
    the rim farthest out: (OD/2) tan(the angle between the normal and the axis)."""
    cosine = max(-1.0, min(1.0, sum(n * a for n, a in zip(normal, axis))))
    return od / 2 * math.tan(min(math.acos(cosine), math.radians(89.0)))


def _stations(path: CenterLine, lo: float, hi: float, breaks: list[float]) -> list[float]:
    """The distances z from the path's far end (`Tube.start`, its end) where a bent tube's
    rings go, from `lo` to `hi` (past the ends): `lo`, `hi`, both ends of every leg, every arc
    cut into steps of at most SWEEP_STEP of turn, and the `breaks` of the diameter profile."""
    total = path.length
    found = {lo, hi, 0.0, total, *breaks}
    s = 0.0  # from the dropout end, where the path starts
    for piece in path.pieces:
        steps = math.ceil(piece.angle / SWEEP_STEP) if hasattr(piece, "angle") else 1
        found.update(total - s - piece.length * i / steps for i in range(steps + 1))
        s += piece.length
    ordered = sorted(z for z in found if lo - 1e-9 <= z <= hi + 1e-9)
    return [z for i, z in enumerate(ordered) if i == 0 or z - ordered[i - 1] > 1e-9]


def _frame_at(path: CenterLine, z: float) -> tuple[Vec3, Vec3]:
    """The center line's point and unit direction of travel (toward the dropout) at distance
    `z` from the far end; past either end the end legs run on straight."""
    total = path.length
    s = min(max(total - z, 0.0), total)
    point, tangent = path.point_at(s), tuple(-t for t in path.tangent_at(s))
    over = z - total if z > total else z if z < 0 else 0.0
    return tuple(p + t * over for p, t in zip(point, tangent)), tangent


def _diameter_at(sections, z: float) -> float:
    """The diameter at `z` of the profile `_sections` lists (cylinders and cones)."""
    for z0, z1, d0, d1 in sections:
        if z0 - 1e-9 <= z <= z1 + 1e-9:
            return d0 + (d1 - d0) * (z - z0) / (z1 - z0)
    raise ValueError(f"No section of the profile reaches z = {z:g}.")


def _sweep(path: CenterLine, sections):
    """The solid of revolution `sections` describes (from `_sections`, z the distance from
    the path's far end), swept along `path` instead of a straight axis: a polyhedron of FN-gon
    rings, each square to the center line there, between a ring at every station.

    A ring is turned from the one before by the least rotation that keeps it square to the
    path (no twist), and its points go u, then v = u x travel, so that the faces below wind
    outward: a quad (j, j+1 of this ring, then of the next) has its normal out of the tube,
    the start cap's polygon runs the other way round from the end cap's. The two ends are
    flat, square to the end legs; the caller cuts or caps them."""
    lo, hi = sections[0][0], sections[-1][1]
    breaks = [z for z0, z1, _, _ in sections for z in (z0, z1)]
    points, u = [], None
    stations = _stations(path, lo, hi, breaks)
    for z in stations:
        center, t = _frame_at(path, z)
        if u is None:
            ref = (0.0, 0.0, 1.0) if abs(t[2]) < 0.99 else (1.0, 0.0, 0.0)
            u = tuple(r - sum(a * b for a, b in zip(ref, t)) * c for r, c in zip(ref, t))
        else:
            u = tuple(a - sum(p * q for p, q in zip(u, t)) * c for a, c in zip(u, t))
        norm = math.sqrt(sum(a * a for a in u))
        u = tuple(a / norm for a in u)
        v = (u[1] * t[2] - u[2] * t[1], u[2] * t[0] - u[0] * t[2], u[0] * t[1] - u[1] * t[0])
        r = _diameter_at(sections, z) / 2
        for j in range(FN):
            a = 2 * math.pi * j / FN
            c, s = r * math.cos(a), r * math.sin(a)
            points.append([m + c * p + s * q for m, p, q in zip(center, u, v)])
    faces = []
    for i in range(len(stations) - 1):
        for j in range(FN):
            q0, q1 = i * FN + j, i * FN + (j + 1) % FN
            faces.append([q0, q1, q1 + FN, q0 + FN])
    faces.append(list(reversed(range(FN))))
    faces.append([(len(stations) - 1) * FN + j for j in range(FN)])
    return polyhedron(points=points, faces=faces)


def _bent_tube(start: Vec3, end: Vec3, od: float, wall: float, cap_angle: float | None,
               taper: Taper | None, path: CenterLine):
    """tube_solid for a bent tube's end features (FR-5a, FR-11): the tube swept along `path`
    (from its dropout node to its far node `start`), its two ends cut square to the end legs.
    The start is cut by the plane through `start` normal to its leg, turned by `cap_angle`
    when capped (stay_tops.cap_normal); the end by the plane through `end` (on the end leg,
    the tang) normal to that leg. The sweep runs past each by what the plane needs; the bore
    is open at both ends, but stops one wall short of a cap. The profile is measured along the
    developed length, from `start` to where the tube physically ends."""
    start_leg = tuple(-t for t in path.end_tangent)
    end_leg = path.start_tangent
    normal = cap_normal(start_leg, 0.0 if cap_angle is None else cap_angle)
    start_od = taper[1] if taper is not None and taper[0] else od
    before = _tilt_reach(start_od, normal, start_leg) + CAP_OVERRUN
    after = CAP_OVERRUN
    total = path.length
    physical = total - math.dist(path.point_at(0.0), end)  # z of `end`, on the first leg
    size = 2 * (total + before + after + max(od, taper[1] if taper else od))
    body = _sweep(path, _sections(physical, -before, total + after, od, taper))
    if wall > 0:
        bore = _sweep(path, _sections(physical, -before - BORE_OVERRUN,
                                      total + after + BORE_OVERRUN, od, taper, 2 * wall))
        if cap_angle is not None:
            behind = tuple(s + wall * n for s, n in zip(start, normal))
            bore -= _half_space(behind, normal, size)
        body -= bore
    return body - _half_space(start, normal, size) - _half_space(end, end_leg, size)


def _wrap_sections(total: float, ends: float, od: float, taper: Taper | None, lo: float,
                   hi: float, trim: float = 0.0) -> list[tuple[float, float, float, float]]:
    """A wrap-around tube's outer profile along its path, z the distance from the right
    dropout node (the path's far end) and `total` at the left one, from `lo` to `hi`, less
    `trim` from every diameter (the pieces of `_sections`). The tube physically ends `ends`
    from each dropout node (its tang; 0 for a plate); a taper runs from each physical end, over
    its length or as far as halfway if that is shorter, and the ring, the middle, keeps the
    large diameter `od`."""
    if taper is None or taper[2] <= 0 or math.isclose(taper[1], od, abs_tol=1e-9):
        return [(lo, hi, od - trim, od - trim)]
    at_start, taper_od, taper_length, _ = taper
    if at_start:
        raise ValueError("A wrap-around seat stay tapers from its dropout ends, not its top.")
    right, left = ends, total - ends
    reach = min(taper_length, (left - right) / 2)
    far_od = taper_od + (od - taper_od) * reach / taper_length
    cuts = [(lo, right, taper_od, taper_od), (right, right + reach, taper_od, far_od),
            (right + reach, left - reach, far_od, far_od), (left - reach, left, far_od, taper_od),
            (left, hi, taper_od, taper_od)]
    return [(z0, z1, d0 - trim, d1 - trim) for z0, z1, d0, d1 in cuts if z1 - z0 > 1e-9]


def _wrap_tube(frame: Frame, tube, left_end: Vec3, right_end: Vec3):
    """The whole wrap-around seat stay (sabcad.wrap): the tube swept along its center line
    from the left dropout node to the right one, hollow at OD - 2 wall, its bore open at both
    ends and each end cut square to its end leg through `left_end` and `right_end`, where the
    stays stop (their tangs, or their nodes for a plate). The profile is measured along the
    developed length from each end (`_wrap_sections`)."""
    path = path_of(frame.nodes, tube)
    total = path.length
    taper = _taper_of(tube)
    ends = math.dist(path.point_at(0.0), left_end)
    size = 2 * (total + 2 * CAP_OVERRUN + tube.od)
    lo, hi = -CAP_OVERRUN, total + CAP_OVERRUN
    body = _sweep(path, _wrap_sections(total, ends, tube.od, taper, lo, hi))
    if tube.wall > 0:
        body -= _sweep(path, _wrap_sections(total, ends, tube.od, taper, lo - BORE_OVERRUN,
                                            hi + BORE_OVERRUN, 2 * tube.wall))
    left_leg = path.start_tangent
    right_leg = tuple(-t for t in path.end_tangent)
    return body - _half_space(left_end, left_leg, size) - _half_space(right_end, right_leg, size)


def tube_solid(start: Vec3, end: Vec3, od: float, wall: float,
               cap_angle: float | None = None, taper: Taper | None = None,
               path: CenterLine | None = None):
    """Round tube of OD `od` along start -> end, hollow at OD - 2 wall when wall > 0, its
    bore running BORE_OVERRUN past each open end.

    With a `cap_angle` (degrees), the start is capped instead (FR-5a). The cap plane passes
    through `start`. Its normal is the tube's axis (end -> start), turned by the angle
    toward the vertical in the tube's vertical plane. So for a tube that rises to its
    start, as a seat stay does, a positive angle tilts the cap toward level.
    - The body runs past `start` by cap_reach plus CAP_OVERRUN, and is cut by the
      half-space beyond the plane.
    - The bore stops one wall thickness short of the plane, measured normal to it, so a
      flat cap closes the end.

    In the frame _aim turns, +x is square to the tube in its vertical plane, pointing down
    for a tube rising to its start, so the plane turns about y by +cap_angle. Each cutting
    cube is moved along the axis first and then turned about the tube's end (`start`, the
    frame's origin), so the bore stop's offset of one wall is a distance normal to the
    plane. The cube's side, 2 (length + run past start + OD), holds every point of the
    tube.

    With a `taper` (taper_at_start, taper_od, taper_length, taper_offset; PRD 5.2) the tube
    is a cone from taper_od at the tapered end over taper_length, then a cylinder of `od`,
    its bore the same shape at 2 wall less. The taper reaches `end`, the tube's physical
    end (the caller passes a tang end for a stay or blade), so the offset is not used here.
    A cap at the start has the diameter there.

    With a `path` (sabcad.tube_shape.Path, from the tube's dropout node to `start`), the tube
    is bent: a ring sweep along it (see _sweep), its profile and bore measured along the
    developed length, and its ends follow its end legs, not the chord: the cap or butt plane
    at the start, and the plane at the end, are normal to the legs there. `end` is on the
    first leg."""
    if path is not None:
        return _bent_tube(start, end, od, wall, cap_angle, taper, path)
    length = math.dist(start, end)
    start_od = taper[1] if taper is not None and taper[0] else od
    past = 0.0 if cap_angle is None else cap_reach(start_od, cap_angle) + CAP_OVERRUN
    body = _lathe(_sections(length, -past, length, od, taper))
    size = 2 * (length + past + max(od, taper[1] if taper else od))
    if wall > 0:
        bottom = -BORE_OVERRUN if cap_angle is None else -past
        bore = _lathe(_sections(length, bottom, length + BORE_OVERRUN, od, taper, 2 * wall))
        if cap_angle is not None:
            bore -= _beyond_cap_plane(cap_angle, wall, size)
        body -= bore
    if cap_angle is not None:
        body -= _beyond_cap_plane(cap_angle, 0.0, size)
    return _aim(body, start, end)


def _steering_up(frame: Frame) -> Vec3:
    """The unit vector up the steering axis."""
    n = frame.nodes
    bottom, top = n["head_tube_bottom"], n["head_tube_top"]
    span = math.dist(bottom, top)
    return tuple((t - b) / span for b, t in zip(bottom, top))


def _socket_floor(frame: Frame) -> Vec3:
    """A point on the plane the blades end on, the bottom of the sockets: SOCKET_DEPTH up the
    steering axis from the crown's bottom face, so CROWN_HEIGHT - SOCKET_DEPTH below the top
    face at the crown race."""
    drop = CROWN_HEIGHT - SOCKET_DEPTH
    return tuple(c - u * drop for c, u in zip(frame.nodes["crown_race"], _steering_up(frame)))


def _blade_leg(frame: Frame, blade) -> Vec3:
    """The unit direction of the blade's end leg at the crown, pointing down the blade."""
    n = frame.nodes
    if blade.bends:
        return tuple(-t for t in path_of(n, blade).end_tangent)
    chord = [e - s for s, e in zip(n[blade.start], n[blade.end])]
    length = math.sqrt(sum(c * c for c in chord))
    return tuple(c / length for c in chord)


def _crown(frame: Frame, values: dict):
    """The crown (see the module doc): the stadium of the blades and the steerer's round boss,
    bored by the steerer and by the two sockets."""
    n = frame.nodes
    up = _steering_up(frame)
    blades = [t for t in frame.tubes if t.name in ("fork_blade_l", "fork_blade_r")]
    blade_od, steerer_od = crown_ods(frame)
    spacing = n["fork_crown_l"][1] - n["fork_crown_r"][1]
    radius = blade_od / 2 + CROWN_WALL
    # Built along +z, top face at z = 0, then turned onto the steering axis and moved to the race.
    ends = [cylinder(r=radius, h=CROWN_HEIGHT, fn=FN).translate([0, side * spacing / 2, 0])
            for side in (-1, 1)]
    bar = cube([2 * radius, spacing, CROWN_HEIGHT]).translate([-radius, -spacing / 2, 0])
    boss = cylinder(r=steerer_od / 2 + CROWN_WALL, h=CROWN_HEIGHT, fn=FN)
    bore = cylinder(d=steerer_od, h=CROWN_HEIGHT + 2, fn=FN)
    flat = (functools.reduce(operator.or_, ends) | bar | boss) - bore.translate([0, 0, -1])
    tilt = math.degrees(math.atan2(up[0], up[2]))  # turn +z onto the steering axis
    crown = flat.translate([0, 0, -CROWN_HEIGHT]).rotate([0, tilt, 0]).translate(
        list(n["crown_race"]))
    # A socket is as wide as its blade's largest OD inside it, from its floor down through the
    # bottom face (where the blade leaves it, CROWN_HEIGHT / cos down its end leg).
    below = _half_space(_socket_floor(frame), up, 2 * (spacing + CROWN_HEIGHT + 2 * radius))
    for blade in blades:
        leg = _blade_leg(frame, blade)
        start = n[blade.start]
        along = CROWN_HEIGHT / -sum(c * u for c, u in zip(leg, up))
        end = tuple(s + CROWN_HEIGHT * 2 * c for s, c in zip(start, leg))
        crown -= _rod(start, end, socket_od(frame, blade, along), beyond=CROWN_HEIGHT) & below
    return crown


Receiver = tuple[Vec3, Vec3, float, Taper | None]


def _receivers(frame: Frame, values: dict) -> dict[str, Receiver]:
    """Receiver name -> (axis start, axis end, OD, taper or None): the tubes that take a
    miter, the BB shell (along y through bb, bb_shell_width long) and the layout's stay
    receiver."""
    n = frame.nodes
    tubes = {t.name: (n[t.start], n[t.end], t.od, _taper_of(t)) for t in frame.tubes}
    receivers = {name: tubes[name] for name in ("seat_tube", "top_tube", "head_tube")}
    x, y, z = n["bb"]
    half = values["bb_shell_width"] / 2
    receivers["bb_shell"] = ((x, y - half, z), (x, y + half, z), values["bb_shell_od"], None)
    receivers["stay receiver"] = receivers[LAYOUTS[frame.layout].receiving_tube]
    return receivers


def _miter_cut(near: Vec3, far: Vec3, od: float, receiver: Receiver, reach: float = 0.0):
    """What to remove at the `near` end of the tube near -> far: the receiver's outer
    solid (its cone and cylinder, keeping their end diameters past the ends), lengthened by
    the tube's length at both ends, within the tube's near half (padded past the end and
    toward the middle by one OD plus `reach`, how far a cap at the near end reaches past it).
    `od` is the tube's widest diameter. A bent tube passes `far` on its end leg at `near`,
    as far from it as the other end is, so the half is the one along that leg, which the
    swept body follows up to its first arc."""
    mid = tuple((a + b) / 2 for a, b in zip(near, far))
    near_half = _rod(mid, near, od + 2, beyond=od + reach)
    start, end, receiver_od, taper = receiver
    beyond = math.dist(near, far)
    length = math.dist(start, end)
    outer = _lathe(_sections(length, -beyond, length + beyond, receiver_od, taper))
    return _aim(outer, start, end) & near_half


def _stay_cap_angle(values: dict) -> float | None:
    """The seat stay tops' cap angle (degrees) when capped, None when butted (FR-5a,
    sabcad.stay_tops.built_cap_angle). Raises ValueError for any other ss_top_style."""
    return built_cap_angle(values["ss_top_style"], values["ss_cap_angle"])


def _prism(points, height: float):
    """The convex polygon `points` (x, y) extruded `height` along +z."""
    return polygon([[x, y] for x, y in points]).linear_extrude(height=height)


def dropout_solid(shape: Shape, *, inner_y: float, thickness: float, sign: int):
    """A dropout plate: the union of the shape's pieces minus its cut-outs (the eye hole
    last), each extruded `thickness`; the cut-outs run CUT_OVERRUN past each face. A shape
    point (px, pz) lands at model (px, y, pz), y from sign * inner_y outward to
    sign * (inner_y + thickness); `sign` is +1 on the left."""
    pieces, cutouts = shape_polygons(shape, FN)
    plate = functools.reduce(operator.or_, (_prism(p, thickness) for p in pieces))
    for hole in cutouts:
        plate -= _prism(hole, thickness + 2 * CUT_OVERRUN).translate([0, 0, -CUT_OVERRUN])
    # Turned about x, the polygon's y becomes z and the extrusion runs toward -y.
    return plate.rotate([90, 0, 0]).translate([0, inner_y + thickness if sign > 0
                                               else -inner_y, 0])


def _tang_ends(frame: Frame, values: dict) -> dict[str, Vec3]:
    """Stay or blade name -> where it stops (tube_end), for each end whose style is not
    the plate."""
    ends = {}
    for end, style in (("rear", values["rear_dropout"]), ("front", values["front_dropout"])):
        if style != PLATE:
            for tube in TANG_TUBES[end]:
                for side in ("l", "r"):
                    ends[f"{tube}_{side}"] = tube_end(frame, f"{tube}_{side}")
    return ends


def part_solids(frame: Frame, values: dict) -> dict[str, object]:
    """One PythonSCAD solid per tube name plus bb_shell, crown and the four dropouts. Tube
    ends are mitered to their receivers (MITERS), the fork blades end at the crown's socket floor; seat stay
    tops are capped or butted (STAY_TOPS)."""
    n = frame.nodes
    receivers = _receivers(frame, values)
    crown = _crown(frame, values)
    floor = _socket_floor(frame)
    stay_cap_angle = _stay_cap_angle(values)
    tang_ends = _tang_ends(frame, values)
    parts = {}
    for t in frame.tubes:
        if t.wrap_radius:  # one tube for both stays: built once, under the left one's name
            if t.name.endswith("_l"):
                parts[t.name] = _wrap_tube(frame, t, tang_ends.get(t.name, n[t.end]),
                                           tang_ends.get("seat_stay_r", n["ss_dropout_r"]))
            continue
        cap_angle = stay_cap_angle if t.name in STAY_TOPS else None
        built_end = tang_ends.get(t.name, n[t.end])
        taper = _taper_of(t)
        widest = t.od if taper is None else max(t.od, t.taper_od)
        path = path_of(n, t) if t.bends else None  # swept: the ends follow its end legs
        solid = tube_solid(n[t.start], built_end, t.od, t.wall, cap_angle, taper, path)
        for node, receiver in MITERS.get(t.name, ()):
            far = built_end if node == t.start else n[t.start]
            if path is not None:  # the half along the end leg at the joint
                leg = tuple(-c for c in path.end_tangent)
                far = tuple(p + leg[i] * math.dist(n[node], far)
                            for i, p in enumerate(n[node]))
            reach = cap_reach(od_at_node(frame, t, t.start), cap_angle) \
                if node == t.start and cap_angle is not None else 0.0
            solid -= _miter_cut(n[node], far, widest, receivers[receiver], reach)
        if t.name.startswith("fork_blade"):  # ends at the sockets' floor
            solid -= _half_space(floor, tuple(-u for u in _steering_up(frame)),
                                 2 * (math.dist(n[t.start], built_end) + widest))
        parts[t.name] = solid
    parts["bb_shell"] = _rod(*receivers["bb_shell"][:3])
    parts["crown"] = crown
    thickness = values["dropout_thickness"]
    plate = [PLATE_LENGTH, thickness, PLATE_HEIGHT]
    for axle, style in (("rear", values["rear_dropout"]), ("front", values["front_dropout"])):
        old = values[f"{axle}_old"]
        x, _, z = n[f"{axle}_axle"]
        y = plate_mid(old, thickness)
        for side, sign in (("l", 1), ("r", -1)):
            if style == PLATE:
                solid = cube(plate, center=True).translate([x, sign * y, z])
            else:
                shape = dropout_shape(axle, style, side, frame, old=old, thickness=thickness)
                solid = dropout_solid(shape, inner_y=old / 2, thickness=thickness, sign=sign)
            parts[f"dropout_{axle}_{side}"] = solid
    return parts


def frame_solid(frame: Frame, values: dict):
    """The whole frame: the union of all `part_solids`."""
    return functools.reduce(operator.or_, part_solids(frame, values).values())


def stl_bytes(frame: Frame, values: dict, folder: Path) -> bytes:
    """The frame rendered to STL bytes that pass `check_stl` (FR-12), so callers can
    build every output before writing any (FR-16).

    PythonSCAD's export() writes only to a file and reports failure only on stderr, so it
    renders into a fresh temporary folder inside `folder` (an unwritable folder raises
    OSError), and the file is checked there: an export that wrote nothing raises
    OutputError. The temporary folder is always removed.
    """
    solid = frame_solid(frame, values)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".sabcad-stl-") as tmp:
        rendered = Path(tmp) / "render.stl"
        export(solid, str(rendered))
        check_stl(rendered)
        return rendered.read_bytes()


def export_stl(frame: Frame, values: dict, path: Path) -> None:
    """Render the frame and write it to `path` through write_checked: the old file is
    replaced only after the new one passes `check_stl`, and is untouched on any failure."""
    path = Path(path)
    write_checked(path, stl_bytes(frame, values, path.parent), check_stl)
