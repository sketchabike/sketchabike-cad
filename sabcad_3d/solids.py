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
  length, then a cylinder of its OD; its bore is the same shape (PRD 5.2);
- mitres (PRD 6.3, 3D conventions): each tube end in MITRES is cut by its receiver's outer
  solid, the receiver's own shape on its axis (a cylinder, or a cone and cylinder when it
  tapers), lengthened by the cut tube's length at both ends so it clears the joint. The cut is kept to the tube's half at
  that end, so the lengthened receiver never removes material elsewhere on the tube. The
  BB shell is a receiver along y through bb; the fork blades are cut by the crown box.
  Bores stay open. Head tube, steerer and stay ends at the dropouts are not cut;
- seat stay tops (STAY_TOPS, FR-5a), by ss_top_style:
  - capped: the stay is cut by the cap plane through its top node, square to the stay
    turned by ss_cap_angle toward level (tube_solid). Its bore stops one wall thickness
    short of that plane, so the part of the end not mitred into the receiver is a flat
    closed cap;
  - butted: the stay ends square at its top node, its bore open;
  either way the dropout end keeps its open bore;
- bb_shell: solid cylinder of bb_shell_od, bb_shell_width long along y, centred on bb;
- crown: a box with its top face at the crown race, CROWN_HEIGHT down the steering axis,
  CROWN_DEPTH across it in the side plane, and across y the blade spacing plus a blade OD;
- dropout_rear_l/r, dropout_front_l/r: with the style "plate", axis-aligned plates
  PLATE_LENGTH (x) by dropout_thickness (y) by PLATE_HEIGHT (z), centred on the axle in x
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

from pythonscad import cube, cylinder, export, polygon

from sabcad.curves import leg_direction
from sabcad.dropouts import (PLATE, PLATE_HEIGHT, PLATE_LENGTH, TANG_TUBES, Shape,
                               dropout_shape, plate_mid, shape_polygons, tube_end)
from sabcad.layouts import LAYOUTS
from sabcad.model import Frame, Vec3
from sabcad.outputs import write_checked
from sabcad.stay_tops import built_cap_angle, cap_normal, cap_offset
from sabcad.tapers import od_at_node
from sabcad_3d.stl import check_stl

FN = 48  # facets per round section (divisible by 4: extents along the axes are exact)
CROWN_HEIGHT = 20.0  # mm along the steering axis
CROWN_DEPTH = 30.0  # mm across the steering axis, in the side (x, z) plane
BORE_OVERRUN = 1.0  # mm the bore runs past each tube end, for a clean open end
CUT_OVERRUN = 1.0  # mm a dropout cut-out runs past each face of the plate, for a clean cut
CAP_OVERRUN = 1.0  # mm a capped tube runs past its cap plane before the plane cuts it

# Mitred tube -> ((node at the joint, receiver), ...) (PRD 6.3, 3D conventions). The
# "stay receiver" is the layout's receiving tube (Layout.receiving_tube): the seat tube on
# a diamond, the top tube on a Hellenic.
MITRES = {
    "seat_tube": (("bb", "bb_shell"),),
    "down_tube": (("bb", "bb_shell"), ("dt_ht", "head_tube")),
    "top_tube": (("st_tt", "seat_tube"), ("tt_ht", "head_tube")),
    "chainstay_l": (("cs_bb_l", "bb_shell"),),
    "chainstay_r": (("cs_bb_r", "bb_shell"),),
    "seat_stay_l": (("ss_top_l", "stay receiver"),),
    "seat_stay_r": (("ss_top_r", "stay receiver"),),
}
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


def _tube_between_planes(start: Vec3, end: Vec3, od: float, wall: float,
                         cap_angle: float | None, taper: Taper | None,
                         legs: tuple[Vec3, Vec3]):
    """tube_solid for a bent tube's end features (FR-5a, FR-11): the tube along start -> end,
    its two ends cut square to `legs` = (the leg at `start`, the leg at `end`), unit vectors
    into the tube. The start is cut by the plane through `start` normal to its leg, turned by
    `cap_angle` when capped (stay_tops.cap_normal); the end by the plane through `end`
    normal to its leg. The body runs past each by what the plane needs; the bore is open at
    both ends, but stops one wall short of a cap."""
    start_leg, end_leg = legs
    length = math.dist(start, end)
    axis = tuple((e - s) / length for s, e in zip(start, end))
    normal = cap_normal(start_leg, 0.0 if cap_angle is None else cap_angle)
    start_od = taper[1] if taper is not None and taper[0] else od
    end_od = taper[1] if taper is not None and not taper[0] else od
    before = _tilt_reach(start_od, normal, axis) + CAP_OVERRUN
    after = _tilt_reach(end_od, end_leg, tuple(-a for a in axis)) + CAP_OVERRUN
    size = 2 * (length + before + after + max(od, taper[1] if taper else od))
    body = _aim(_lathe(_sections(length, -before, length + after, od, taper)), start, end)
    if wall > 0:
        bore = _aim(_lathe(_sections(length, -before - BORE_OVERRUN,
                                     length + after + BORE_OVERRUN, od, taper, 2 * wall)),
                    start, end)
        if cap_angle is not None:
            behind = tuple(s + wall * n for s, n in zip(start, normal))
            bore -= _half_space(behind, normal, size)
        body -= bore
    return body - _half_space(start, normal, size) - _half_space(end, end_leg, size)


def tube_solid(start: Vec3, end: Vec3, od: float, wall: float,
               cap_angle: float | None = None, taper: Taper | None = None,
               legs: tuple[Vec3, Vec3] | None = None):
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

    With `legs`, the tube is bent and its ends follow its end legs, not the chord (see
    _tube_between_planes): the cap or butt plane at the start, and the plane at the end, are
    normal to the legs there."""
    if legs is not None:
        return _tube_between_planes(start, end, od, wall, cap_angle, taper, legs)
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


def _crown(frame: Frame, values: dict):
    n = frame.nodes
    bottom, top = n["head_tube_bottom"], n["head_tube_top"]
    span = math.dist(bottom, top)
    up = [(t - b) / span for b, t in zip(bottom, top)]
    blade = next(t for t in frame.tubes if t.name == "fork_blade_l")
    width = n["fork_crown_l"][1] - n["fork_crown_r"][1] + od_at_node(frame, blade, blade.start)
    box = cube([CROWN_DEPTH, width, CROWN_HEIGHT], center=True)
    tilt = math.degrees(math.atan2(up[0], up[2]))  # turn +z onto the steering axis
    centre = [c - u * CROWN_HEIGHT / 2 for c, u in zip(n["crown_race"], up)]
    return box.rotate([0, tilt, 0]).translate(centre)


Receiver = tuple[Vec3, Vec3, float, Taper | None]


def _receivers(frame: Frame, values: dict) -> dict[str, Receiver]:
    """Receiver name -> (axis start, axis end, OD, taper or None): the tubes that take a
    mitre, the BB shell (along y through bb, bb_shell_width long) and the layout's stay
    receiver."""
    n = frame.nodes
    tubes = {t.name: (n[t.start], n[t.end], t.od, _taper_of(t)) for t in frame.tubes}
    receivers = {name: tubes[name] for name in ("seat_tube", "top_tube", "head_tube")}
    x, y, z = n["bb"]
    half = values["bb_shell_width"] / 2
    receivers["bb_shell"] = ((x, y - half, z), (x, y + half, z), values["bb_shell_od"], None)
    receivers["stay receiver"] = receivers[LAYOUTS[frame.layout].receiving_tube]
    return receivers


def _mitre_cut(near: Vec3, far: Vec3, od: float, receiver: Receiver, reach: float = 0.0,
               pad: float = 0.0):
    """What to remove at the `near` end of the tube near -> far: the receiver's outer
    solid (its cone and cylinder, keeping their end diameters past the ends), lengthened by
    the tube's length at both ends, within the tube's near half (padded past the end and
    toward the middle by one OD plus `reach`, how far a cap at the near end reaches past it).
    `od` is the tube's widest diameter. A bent tube passes `far` on its end leg at `near`,
    as far from it as the other end is, so the half is the one along that leg; `pad` widens
    it by how far the tube's body, a rod along its chord until it is swept (Task 5), strays
    from that leg across the half."""
    mid = tuple((a + b) / 2 for a, b in zip(near, far))
    near_half = _rod(mid, near, od + 2 + 2 * pad, beyond=od + reach)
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
    ends are mitred to their receivers (MITRES), the fork blades to the crown; seat stay
    tops are capped or butted (STAY_TOPS)."""
    n = frame.nodes
    receivers = _receivers(frame, values)
    crown = _crown(frame, values)
    stay_cap_angle = _stay_cap_angle(values)
    tang_ends = _tang_ends(frame, values)
    parts = {}
    for t in frame.tubes:
        cap_angle = stay_cap_angle if t.name in STAY_TOPS else None
        built_end = tang_ends.get(t.name, n[t.end])
        taper = _taper_of(t)
        widest = t.od if taper is None else max(t.od, t.taper_od)
        legs = None
        if t.bends:  # the ends follow the end legs (FR-5, FR-5a, FR-11)
            legs = (leg_direction(n, t, at_dropout=False), leg_direction(n, t, at_dropout=True))
        solid = tube_solid(n[t.start], built_end, t.od, t.wall, cap_angle, taper, legs)
        for node, receiver in MITRES.get(t.name, ()):
            far = built_end if node == t.start else n[t.start]
            pad = 0.0
            if legs is not None:  # the half along the end leg, wide enough for the chord rod
                chord_mid = tuple((a + b) / 2 for a, b in zip(n[node], far))
                far = tuple(p + legs[0][i] * math.dist(n[node], far)
                            for i, p in enumerate(n[node]))
                pad = math.dist(chord_mid, tuple((a + b) / 2 for a, b in zip(n[node], far)))
            reach = cap_reach(od_at_node(frame, t, t.start), cap_angle) \
                if node == t.start and cap_angle is not None else 0.0
            solid -= _mitre_cut(n[node], far, widest, receivers[receiver], reach, pad)
        if t.name.startswith("fork_blade"):
            solid -= crown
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
