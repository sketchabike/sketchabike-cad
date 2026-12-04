# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""3D model and STL export: FR-5a (seat stay tops), FR-8, FR-9, FR-10, FR-11, FR-12, FR-16.

Sizes are read back from the PythonSCAD objects (bounding boxes, and volumes from their
meshes) and from the written STL. Expected values come from the hand-worked example HW-1
(tests/data/reference_frames.py) and the design inputs, not from the model code.
"""

import math
import os
import re
from pathlib import Path

import pytest

from data.reference_frames import HW1
from sabcad.drawing.rear import rear_views
from sabcad.dropouts import (PLATE_HEIGHT, PLATE_LENGTH, direction, hidden_limit,
                               plate_mid, slot_segment, tang_radius, tube_end)
from sabcad.layouts import LAYOUTS
from sabcad.outputs import OutputError
from sabcad import tapers
from sabcad.params import defaults
from sabcad.solve import solve
from sabcad.stay_tops import built_cap_angle, cap_offset
from sabcad_3d import solids
from sabcad_3d.solids import export_stl, frame_solid, part_solids, tube_solid
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.pythonscad

VALUES = HW1["values"]
ROUND = 0.005  # a faceted round section is within 0.5 % of the true circle's area
# Plate -> (axle node, O.L.D. input, side sign) (FR-11).
DROPOUTS = {"dropout_rear_l": ("rear_axle", "rear_old", 1),
            "dropout_rear_r": ("rear_axle", "rear_old", -1),
            "dropout_front_l": ("front_axle", "front_old", 1),
            "dropout_front_r": ("front_axle", "front_old", -1)}


# The plate dropouts: a stay or blade runs to its node, as before the other styles (FR-11).
PLATES = dict(rear_dropout="plate", front_dropout="plate")


def _no_walls(values):
    return {k: (0.0 if k.endswith("_wall") else v) for k, v in values.items()}


@pytest.fixture(scope="module")
def hw1():
    frame = solve(VALUES)
    return frame, part_solids(frame, VALUES)


def _box(solid):
    """(min corner, size) of a solid's bounding box, as tuples of floats."""
    return tuple(solid.position), tuple(solid.size)


def _volume(solid) -> float:
    """Enclosed volume from the solid's mesh (divergence theorem, fan per face)."""
    vertices, faces = solid.mesh()
    total = 0.0
    for face in faces:
        a = vertices[face[0]]
        for i in range(1, len(face) - 1):
            b, c = vertices[face[i]], vertices[face[i + 1]]
            total += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                      + a[2] * (b[0] * c[1] - b[1] * c[0]))
    return abs(total) / 6.0


def _stl_vertices(path: Path) -> list[tuple[float, float, float]]:
    text = path.read_text()
    assert text.startswith("solid"), "PythonSCAD writes ASCII STL"
    return [tuple(map(float, m.groups()))
            for m in re.finditer(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", text)]


# --- FR-9 to FR-11: parts ------------------------------------------------------------------


def test_parts(hw1):
    """FR-9, FR-10, FR-11: one solid per tube plus the BB shell, crown and four dropout
    plates; the BB shell is bb_shell_width along y and bb_shell_od across, at the BB."""
    frame, parts = hw1
    want = {t.name for t in frame.tubes} | {"bb_shell", "crown"} | set(DROPOUTS)
    assert set(parts) == want
    assert {"steerer", "head_tube", "fork_blade_l", "fork_blade_r"} <= set(parts)
    low, size = _box(parts["bb_shell"])
    assert size == pytest.approx((VALUES["bb_shell_od"], VALUES["bb_shell_width"],
                                  VALUES["bb_shell_od"]), abs=0.1)
    assert [lo + s / 2 for lo, s in zip(low, size)] == pytest.approx([0, 0, 0], abs=0.1)


def test_head_tube_length(hw1):
    """FR-9: the head tube is head_tube_length long at its OD: its bounding box height
    is L sin(HTA) + OD cos(HTA), so L read back from the box is 140 mm (HW-1)."""
    _, parts = hw1
    hta = math.radians(VALUES["head_angle"])
    od = VALUES["head_tube_od"]
    _, (_, _, height) = _box(parts["head_tube"])
    assert (height - od * math.cos(hta)) / math.sin(hta) == pytest.approx(140.0, abs=0.1)
    assert VALUES["head_tube_length"] == 140.0


@pytest.mark.parametrize("name", DROPOUTS)
def test_dropout_plates(name):
    """FR-11: one plate per side per axle, dropout_thickness along y, 40 mm along x and
    30 mm along z, centred on the axle in x and z; its inner face at y = +-O.L.D./2 and
    its outer face dropout_thickness further out. The chainstay spacing is set off the
    plate mid-plane (but within the plate) to show the rear plates follow rear_old, not
    the stays."""
    values = dict(VALUES, cs_spacing_dropout=125.0, dropout_thickness=8.0, **PLATES)
    frame = solve(values)
    low, size = _box(part_solids(frame, values)[name])
    assert size == pytest.approx((40.0, 8.0, 30.0), abs=0.1)
    assert (PLATE_LENGTH, PLATE_HEIGHT) == (40.0, 30.0)  # PRD FR-11 plate definition
    axle, old, sign = DROPOUTS[name]
    hand = HW1["nodes"][axle]
    assert (low[0] + size[0] / 2, low[2] + size[2] / 2) == pytest.approx(hand, abs=0.1)
    inner, outer = sorted((abs(low[1]), abs(low[1] + size[1])))
    assert (inner, outer) == pytest.approx((values[old] / 2, values[old] / 2 + 8.0), abs=0.01)
    assert (low[1] + size[1] / 2) * sign > 0  # left plate at +y, right at -y


def test_crown(hw1):
    """FR-10: a simple crown at the crown race joins both blade tops: a box 20 mm along
    the steering axis (top face at crown_race), 30 mm deep across it in the side plane,
    and fork_blade_spacing_crown + fork_blade_od wide in y. Expected bounding box by hand:
    tilted at the head angle, it is 30 sin(HTA) + 20 cos(HTA) in x, 30 cos(HTA) +
    20 sin(HTA) in z, centred 10 mm down the steering axis from crown_race."""
    frame, parts = hw1
    hta = math.radians(VALUES["head_angle"])
    width = VALUES["fork_blade_spacing_crown"] + VALUES["fork_blade_od"]
    low, size = _box(parts["crown"])
    assert size == pytest.approx((30 * math.sin(hta) + 20 * math.cos(hta), width,
                                  30 * math.cos(hta) + 20 * math.sin(hta)), abs=0.01)
    rx, ry, rz = frame.nodes["crown_race"]
    # The steering axis points up and back: (-cos HTA, 0, sin HTA); 10 mm down it.
    want = (rx + 10 * math.cos(hta), ry, rz - 10 * math.sin(hta))
    centre = tuple(lo + s / 2 for lo, s in zip(low, size))
    assert centre == pytest.approx(want, abs=0.01)


def _tube_solids(frame):
    """Every Frame tube before mitring (FR-8: a cylinder on its centre line; a tapering one,
    PRD 5.2, with its taper, to its nodes: the model's plate-dropout stays end there)."""
    n = frame.nodes
    return {t.name: tube_solid(n[t.start], n[t.end], t.od, t.wall, taper=solids._taper_of(t))
            for t in frame.tubes}


def test_tubes_on_centre_lines(hw1):
    """FR-8: every tube lies on its solved centre line: before mitring, its bounding-box
    centre is the midpoint of its start and end nodes; the uncut parts (head tube,
    steerer: PRD 6.3, 3D conventions) are those solids; and the left chainstay is on the
    rider's left (y > 0), which a mirrored heading would swap."""
    frame, parts = hw1
    tubes = _tube_solids(frame)
    for tube in frame.tubes:
        low, size = _box(tubes[tube.name])
        centre = [lo + s / 2 for lo, s in zip(low, size)]
        mid = [(a + b) / 2 for a, b in zip(frame.nodes[tube.start], frame.nodes[tube.end])]
        assert centre == pytest.approx(mid, abs=0.01), tube.name
    for name in ("head_tube", "steerer"):
        assert sum(_box(parts[name]), ()) == pytest.approx(sum(_box(tubes[name]), ()),
                                                           abs=1e-6), name
    low, size = _box(parts["chainstay_l"])
    assert low[1] + size[1] / 2 > 0


# --- FR-8: round tubes, hollow when a wall is given ---------------------------------------


@pytest.mark.parametrize("walls", ["default", "zero"])
def test_tube_volumes(walls):
    """FR-8: every tube is round at its OD along its solved centre line: before mitring
    its volume is pi/4 OD^2 L when the wall is 0 and pi/4 (OD^2 - (OD - 2 wall)^2) L
    otherwise (to the faceting tolerance). Uncut parts keep that volume; mitred ones lose
    some (PRD 6.3, 3D conventions)."""
    values = VALUES if walls == "default" else _no_walls(VALUES)
    frame = solve(values)
    tubes = _tube_solids(frame)
    parts = part_solids(frame, values)
    for tube in frame.tubes:
        length = math.dist(frame.nodes[tube.start], frame.nodes[tube.end])
        inner = tube.od - 2 * tube.wall if tube.wall > 0 else 0.0
        want = math.pi / 4 * (tube.od ** 2 - inner ** 2) * length
        uncut = _volume(tubes[tube.name])
        assert uncut == pytest.approx(want, rel=ROUND), tube.name
        if tube.name in ("head_tube", "steerer"):
            assert _volume(parts[tube.name]) == pytest.approx(uncut, rel=1e-9), tube.name
        else:
            assert _volume(parts[tube.name]) < uncut - 1, tube.name  # mm^3


def test_hollow():
    """FR-8: with the default walls the whole frame has less volume than with every
    wall 0 (solid tubes)."""
    hollow = _volume(frame_solid(solve(VALUES), VALUES))
    solid = _volume(frame_solid(solve(_no_walls(VALUES)), _no_walls(VALUES)))
    assert hollow < solid


# --- PRD 6.3, 3D conventions: mitres --------------------------------------------------------
#
# Probes: PythonSCAD's inside(point) on one part. Probe points sit in the middle of the
# tube wall (so neither the faceted outer surface nor the bore is near) and MARGIN from the
# receiver's true outer surface, well past the 48-facet sag (under 0.05 mm here).

MARGIN = 0.3  # mm
STEP = 0.25  # mm between samples along a tube
ANGLES = 12  # probe angles around a tube


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(a):
    length = math.sqrt(_dot(a, a))
    return tuple(x / length for x in a)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _outside_cylinder(a, b, od):
    """Signed distance of a point outside the endless cylinder of diameter od on line a-b
    (negative inside): the receiver's outer solid, lengthened to clear the joint."""
    u = _unit(_sub(b, a))

    def clearance(p):
        d = _sub(p, a)
        along = _dot(d, u)
        return math.sqrt(max(_dot(d, d) - along * along, 0.0)) - od / 2
    return clearance


def _outside_crown(frame, values):
    """Signed distance (Chebyshev, enough for the sign) outside the crown box (FR-10):
    top face at the crown race, 20 mm down the steering axis, 30 mm deep in the side plane,
    fork_blade_spacing_crown + fork_blade_od wide."""
    n = frame.nodes
    up = _unit(_sub(n["head_tube_top"], n["head_tube_bottom"]))
    across = _cross((0.0, 1.0, 0.0), up)
    centre = tuple(c - 10 * u for c, u in zip(n["crown_race"], up))
    width = values["fork_blade_spacing_crown"] + values["fork_blade_od"]

    def clearance(p):
        d = _sub(p, centre)
        return max(abs(_dot(d, up)) - 10, abs(_dot(d, across)) - 15, abs(d[1]) - width / 2)
    return clearance


def _receivers(frame, values):
    """Receiver name -> clearance function (PRD 6.3: the BB shell is a cylinder of
    bb_shell_od along y through bb)."""
    n = frame.nodes
    bb = n["bb"]
    found = {"bb_shell": _outside_cylinder(bb, (bb[0], bb[1] + 1, bb[2]),
                                           values["bb_shell_od"]),
             "crown": _outside_crown(frame, values)}
    for tube in ("seat_tube", "top_tube", "head_tube"):
        t = next(t for t in frame.tubes if t.name == tube)
        found[tube] = _outside_cylinder(n[t.start], n[t.end], t.od)
    return found


def _joints(layout):
    """(tube, node at the joint, receiver) for every mitred joint (PRD 6.3)."""
    stays = "seat_tube" if layout == "diamond" else "top_tube"
    return [("seat_tube", "bb", "bb_shell"), ("down_tube", "bb", "bb_shell"),
            ("chainstay_l", "cs_bb_l", "bb_shell"), ("chainstay_r", "cs_bb_r", "bb_shell"),
            ("down_tube", "dt_ht", "head_tube"), ("top_tube", "tt_ht", "head_tube"),
            ("top_tube", "st_tt", "seat_tube"),
            ("seat_stay_l", "ss_top_l", stays), ("seat_stay_r", "ss_top_r", stays),
            ("fork_blade_l", "fork_crown_l", "crown"),
            ("fork_blade_r", "fork_crown_r", "crown")]


def _od_at(frame, tube, near, s):
    """The tube's outside diameter `s` mm from its `near` end along the axis: its OD, or for
    a tapering tube (PRD 5.2) the profile's, measured from the tapered end's node."""
    if tube.taper_node is None:
        return tube.od
    n = frame.nodes
    d = s if near == tube.taper_node else math.dist(n[tube.start], n[tube.end]) - s
    return tapers.od_at(tube, d)


def _taper_delta(values, base):
    """The volume a tube `base` ("seat_stay", ...) loses to its taper (PRD 5.2) against the
    straight tube, from the inputs: over the taper length, the cone-frustum shell from
    `taper_od` to `od` less the cylinder shell, with the 48-gon section's area factor (a
    faceted frustum is that fraction of the round one's volume)."""
    od, wall = values[f"{base}_od"], values[f"{base}_wall"]
    end_od, length = values[f"{base}_taper_od"], values[f"{base}_taper_length"]

    def frustum(h, d1, d2):
        return math.pi * h / 12 * (d1 * d1 + d1 * d2 + d2 * d2)

    shell = frustum(length, end_od, od) - frustum(length, end_od - 2 * wall, od - 2 * wall)
    cylinder = length * math.pi / 4 * (od**2 - (od - 2 * wall) ** 2)
    facet = math.sin(2 * math.pi / solids.FN) * solids.FN / (2 * math.pi)
    return (shell - cylinder) * facet


STRAIGHT_STAYS = {"seat_stay_taper_length": 0.0, "chainstay_taper_length": 0.0}


def _wall_point(frame, tube, near, s, angle, r=None):
    """The point mid-wall (or `r` from the axis), `s` mm from the `near` end along the
    tube, at `angle` around its axis; mid-wall follows the tube's diameter there."""
    n = frame.nodes
    far = n[tube.end] if near == tube.start else n[tube.start]
    axis = _unit(_sub(far, n[near]))
    side = _unit(_cross(axis, (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)))
    other = _cross(axis, side)
    if r is None:
        od = _od_at(frame, tube, near, s)
        r = od / 2 - tube.wall / 2 if tube.wall > 0 else od / 4
    return tuple(c + s * a + r * (math.cos(angle) * e1 + math.sin(angle) * e2)
                 for c, a, e1, e2 in zip(n[near], axis, side, other))


_MODELS = {}


def _model(layout, **changes):
    """(frame, values, parts) for the PRD 5.2 defaults with `layout` (cached)."""
    key = (layout, tuple(sorted(changes.items())))
    if key not in _MODELS:

        values = dict(defaults(), layout=layout, **changes)
        frame = solve(values)
        _MODELS[key] = frame, values, part_solids(frame, values)
    return _MODELS[key]


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("joint", range(11), ids=lambda i: _joints("diamond")[i][0] + "@"
                         + _joints("diamond")[i][1])
def test_mitre(layout, joint):
    """PRD 6.3, 3D conventions: each listed tube end is cut by its receiver's outer solid
    (the BB shell, head tube, seat tube, the top tube for Hellenic seat stays, the crown box
    for the fork blades). Around the tube, the last mid-wall point inside the receiver
    (by MARGIN) has no material, and the first one past it outside the receiver keeps its
    material. At least one angle reaches into the receiver, so the check is not empty."""
    frame, values, parts = _model(layout)
    name, near, receiver = _joints(layout)[joint]
    tube = next(t for t in frame.tubes if t.name == name)
    clearance = _receivers(frame, values)[receiver]
    part = parts[name]
    half = math.dist(frame.nodes[tube.start], frame.nodes[tube.end]) / 2
    cut = 0
    for k in range(ANGLES):
        angle = 2 * math.pi * k / ANGLES
        points = [_wall_point(frame, tube, near, STEP * (i + 1), angle)
                  for i in range(int(half / STEP))]
        inside = [i for i, p in enumerate(points) if clearance(p) < -MARGIN]
        start = inside[-1] + 1 if inside else 0
        outside = next(p for p in points[start:] if clearance(p) > MARGIN)
        if inside:
            cut += 1
            assert not part.inside(list(points[inside[-1]])), (name, near, k)
        assert part.inside(list(outside)), (name, near, k)
    assert cut > 0, (name, near)


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("stay", ["seat_stay_l", "seat_stay_r"])
def test_seat_stay_top_capped(layout, stay):
    """PRD 6.3, 3D conventions: seat stay tops are capped: the bore stops one wall
    thickness short of the top node. Half a wall in from the top end, halfway out from the
    centre on the side away from the receiver (outside it by MARGIN, so not mitred away),
    there is material where an open tube has its bore; one wall plus 1 mm in, the bore is
    there again."""
    frame, values, parts = _model(layout)
    tube = next(t for t in frame.tubes if t.name == stay)
    clearance = _receivers(frame, values)["seat_tube" if layout == "diamond" else "top_tube"]
    r = (tube.od / 2 - tube.wall) / 2
    angle = max((2 * math.pi * k / ANGLES for k in range(ANGLES)),
                key=lambda a: clearance(_wall_point(frame, tube, tube.start, 0, a, r)))
    cap = _wall_point(frame, tube, tube.start, tube.wall / 2, angle, r)
    bore = _wall_point(frame, tube, tube.start, tube.wall + 1, angle, r)
    assert tube.wall > 0 and min(clearance(cap), clearance(bore)) > MARGIN
    open_tube = _tube_solids(frame)[stay]
    assert not open_tube.inside(list(cap))
    assert parts[stay].inside(list(cap))
    assert not parts[stay].inside(list(bore))


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("stay", ["seat_stay_l", "seat_stay_r"])
def test_seat_stay_dropout_end_open(layout, stay):
    """PRD 6.3, 3D conventions: the seat stay's dropout end keeps its open bore: 0.5 mm in
    from that end there is no material on the axis, and the wall is there."""
    frame, _, parts = _model(layout, **PLATES)
    tube = next(t for t in frame.tubes if t.name == stay)
    axis = _wall_point(frame, tube, tube.end, 0.5, 0, r=0)
    wall = _wall_point(frame, tube, tube.end, 0.5, 0)
    assert not parts[stay].inside(list(axis))
    assert parts[stay].inside(list(wall))


# --- FR-5a: seat stay tops, capped by the cap plane or butted -------------------------------
#
# The cap plane passes through the stay's top node, normal to the stay's axis turned by
# ss_cap_angle in the stay's side-view plane, toward level for a positive angle. The stay
# is cut by it, and its bore stops one wall thickness short of it, measured normal to it.
# A butted stay ends square at its top node, with its bore open. Either way the stay is
# mitred to the tube it joins. The stays' positions come from the solver (ss_overlap).

STAYS = ("seat_stay_l", "seat_stay_r")
STAYS_JOIN = {"diamond": "seat_tube", "hellenic": "top_tube"}  # the tube the stays join
# Each seat stay's volume (mm^3) at the PRD defaults (ss_overlap 8, capped, ss_cap_angle 0),
# measured from the model as it was before the cap angle and butted tops: the volume before
# this change at the defaults.
VOLUME_BEFORE_CAP_ANGLE = {
    ("diamond", "seat_stay_l"): 18467.08687866392,
    ("diamond", "seat_stay_r"): 18467.086878664923,
    ("hellenic", "seat_stay_l"): 21985.892188542497,
    ("hellenic", "seat_stay_r"): 21985.89218853993,
}


def _stay_axes(frame, stay):
    """(tube, dropout end, top node, axis, up, side) of the seat stay `stay` (FR-5a): `axis`
    is the unit vector from its dropout end to its top node, `up` is square to it in its
    side-view plane (the plane holding the axis and the vertical), toward +z, and `side`
    is square to both."""
    tube = next(t for t in frame.tubes if t.name == stay)
    dropout, top = frame.nodes[tube.end], frame.nodes[tube.start]
    axis = _unit(_sub(top, dropout))
    up = _unit(_sub((0.0, 0.0, 1.0), tuple(axis[2] * a for a in axis)))
    return tube, dropout, top, axis, up, _cross(axis, up)


def _cap_normal(axis, up, angle):
    """The cap plane's outward normal (FR-5a): the stay's axis turned by `angle` degrees
    toward `up`, in the side-view plane. For a stay rising to its top node, as seat stays
    do, that turns the normal toward the vertical, so the plane tilts toward level."""
    a = math.radians(angle)
    normal = tuple(math.cos(a) * x + math.sin(a) * u for x, u in zip(axis, up))
    assert axis[2] > 0 and (normal[2] > axis[2]) == (angle > 0)
    return normal


def _across(top, axis, up, side, along, r, phi):
    """The point `along` the axis from the top node (negative: toward the dropout end) and
    `r` from the axis, at `phi` from `up` toward `side`."""
    return tuple(t + along * a + r * (math.cos(phi) * u + math.sin(phi) * s)
                 for t, a, u, s in zip(top, axis, up, side))


def _on_cap_plane(top, axis, up, side, normal, r, phi):
    """The point of the cap plane (normal `normal`, through the top node) `r` from the axis
    at `phi`: moved along the axis from the top node's section onto the plane."""
    q = _across(top, axis, up, side, 0.0, r, phi)
    along = -_dot(_sub(q, top), normal) / _dot(axis, normal)
    return tuple(c + along * a for c, a in zip(q, axis))


def _farthest(solid, origin, axis):
    """The largest distance along `axis` from `origin` of the solid's mesh vertices: its
    farthest material that way, since a polyhedron's farthest point is a vertex."""
    vertices, _ = solid.mesh()
    return max(_dot(_sub(v, origin), axis) for v in vertices)


def _shift(p, by, direction):
    return tuple(c + by * d for c, d in zip(p, direction))


@pytest.mark.parametrize("stays", ["straight", "tapered"])
@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_defaults_unchanged(layout, stays):
    """FR-5a: the PRD defaults (ss_overlap 8, capped, ss_cap_angle 0) keep the seat stays of
    the model before the cap angle and butted tops: each stay's volume is the one measured
    from that model (VOLUME_BEFORE_CAP_ANGLE), within 1e-6 relative. That model was
    straight; the default stay tapers (PRD 5.2), so for it the volume is that less what the
    taper removes (`_taper_delta`, from the inputs)."""
    tapered = stays == "tapered"
    # The volumes were measured at a seat stay offset of 25, then the default: pinned.
    _, values, parts = _model(layout, seat_stay_offset=25.0, **PLATES,
                              **({} if tapered else STRAIGHT_STAYS))
    assert (values["ss_overlap"], values["ss_top_style"], values["ss_cap_angle"]) == \
        (8.0, "capped", 0.0)
    for stay in STAYS:
        want = VOLUME_BEFORE_CAP_ANGLE[layout, stay]
        if tapered:
            want += _taper_delta(values, "seat_stay")
        assert _volume(parts[stay]) == pytest.approx(want, rel=1e-6), stay


@pytest.mark.parametrize("layout, hand_tip", [("diamond", 490.3887), ("hellenic", 585.3380)])
@pytest.mark.parametrize("stay", STAYS)
def test_cap_plane_tilt(layout, hand_tip, stay):
    """FR-5a: a capped stay is cut by the cap plane. At ss_overlap 2 and a cap angle of +30
    degrees the tilted cap's far edge is clear of the tube the stays join (the seat tube on
    a diamond, the top tube on a Hellenic). So the stay's farthest material along its axis
    from its dropout end, read from the solid's mesh, is the hand value L + (OD/2) tan 30,
    within 0.01 mm: 485.7699 + 8 tan 30 = 490.3887 (diamond) and 580.7191 + 8 tan 30 =
    585.3380 (Hellenic), with L the stay's true length between its solved nodes. That is the
    length to tip (seat_stay_tip). The cap face is that plane: at points on it across the
    stay, outside the joined tube by MARGIN, MARGIN beyond the plane is empty and MARGIN
    inside it is solid."""
    frame, values, parts = _model(layout, ss_overlap=2.0, ss_cap_angle=30.0)
    tube, dropout, top, axis, up, side = _stay_axes(frame, stay)
    hand = math.dist(dropout, top) + tube.od / 2 * math.tan(math.radians(30))
    assert hand == pytest.approx(hand_tip, abs=1e-4)
    tip = _farthest(parts[stay], dropout, axis)
    assert tip == pytest.approx(hand_tip, abs=0.01)
    assert tip == pytest.approx(frame.numbers["seat_stay_tip"], abs=0.01)
    normal = _cap_normal(axis, up, 30.0)
    clearance = _receivers(frame, values)[STAYS_JOIN[layout]]
    probes = 0
    for r in (1.75, 3.5, 5.25, 7.0):
        for k in range(ANGLES):
            q = _on_cap_plane(top, axis, up, side, normal, r, 2 * math.pi * k / ANGLES)
            beyond, inside = _shift(q, MARGIN, normal), _shift(q, -MARGIN, normal)
            if min(clearance(beyond), clearance(inside)) > MARGIN:
                probes += 1
                assert not parts[stay].inside(list(beyond)), (r, k)
                assert parts[stay].inside(list(inside)), (r, k)
    assert probes >= 3 * ANGLES, probes


# The length to tip at ss_overlap 12, capped at -30 degrees (diamond, PRD defaults
# otherwise), from the independent sampling oracle `_oracle_tip` in tests/test_stay_tops.py,
# which samples the bar's end without length_to_tip: 491.11566468.
ORACLE_TIP_12_MINUS_30 = 491.1157


@pytest.mark.parametrize("stay", STAYS)
def test_cap_tip_inside_the_tube(stay):
    """FR-5a: at ss_overlap 12 and a cap angle of -30 degrees the tilted cap's far edge is
    inside the seat tube, so the mitre cuts it back: the length to tip falls short of the
    clear-edge value L + (OD/2) tan 30 by more than 0.1 mm. The stay's farthest material
    along its axis from its dropout end, read from the solid's mesh, is the oracle's
    ORACLE_TIP_12_MINUS_30 and the length to tip (seat_stay_tip), each within 0.01 mm. That
    is the tolerance the clear-edge case uses; here the 48-facet rounds move the edge's
    crossing into the tube by under 0.001 mm (measured)."""
    frame, _, parts = _model("diamond", ss_overlap=12.0, ss_cap_angle=-30.0)
    tube, dropout, top, axis, _, _ = _stay_axes(frame, stay)
    clear = math.dist(dropout, top) + tube.od / 2 * math.tan(math.radians(30))
    assert ORACLE_TIP_12_MINUS_30 < clear - 0.1
    tip = _farthest(parts[stay], dropout, axis)
    assert tip == pytest.approx(ORACLE_TIP_12_MINUS_30, abs=0.01)
    assert tip == pytest.approx(frame.numbers["seat_stay_tip"], abs=0.01)


@pytest.mark.parametrize("layout, angle", [("diamond", 0.0), ("hellenic", 0.0),
                                           ("hellenic", 45.0)])
@pytest.mark.parametrize("stay", STAYS)
def test_mesh_tip_whole_end_inside(layout, angle, stay):
    """FR-5a, PRD 6.3 3D conventions: the 48-facet mesh puts a stay's tip within about
    0.35 mm of the exact length to tip when its whole end lies inside the tube it joins
    (measured: 0.07 mm short to 0.32 mm past). At ss_overlap 16 (the stay's OD, full
    overlap) the mitre sets the tip, short of the clear-edge value L + (OD/2) tan|a|. The
    tip read from the mesh, less the length to tip (seat_stay_tip), is within 0.35 mm
    either way: capped at 0 it is about 0.32 mm past (diamond) and 0.30 mm past
    (Hellenic); Hellenic at +45 degrees is the measured short end, about 0.07 mm short."""
    frame, values, parts = _model(layout, ss_overlap=16.0, ss_cap_angle=angle)
    tube, dropout, top, axis, _, _ = _stay_axes(frame, stay)
    assert values["ss_overlap"] >= tube.od and values["ss_top_style"] == "capped"
    clear = math.dist(dropout, top) + tube.od / 2 * math.tan(math.radians(angle))
    assert frame.numbers["seat_stay_tip"] < clear - 0.1
    over = _farthest(parts[stay], dropout, axis) - frame.numbers["seat_stay_tip"]
    assert abs(over) <= 0.35, over


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("stay", STAYS)
def test_cap_bore_stop_normal_to_plane(layout, stay):
    """FR-5a, PRD 6.3 3D conventions: a capped stay's bore stops one wall thickness short of
    the cap plane, measured normal to it. At the steepest cap angle, 60 degrees, across the
    bore (outside the tube the stays join by MARGIN): points 0.2 mm less than one wall from
    the plane are solid, which a bore stopped one wall short along the axis (half a wall
    from the plane at 60 degrees) would leave empty; points MARGIN more than one wall from
    it are the bore."""
    frame, values, parts = _model(layout, ss_overlap=2.0, ss_cap_angle=60.0)
    tube, _, top, axis, up, side = _stay_axes(frame, stay)
    # A bore stopped along the axis would reach more than 0.1 mm past the solid probes.
    assert tube.wall * math.cos(math.radians(60)) < tube.wall - 0.2 - 0.1
    normal = _cap_normal(axis, up, 60.0)
    clearance = _receivers(frame, values)[STAYS_JOIN[layout]]
    probes = 0
    for r in (0.0, 2.5, 5.0):
        for k in range(ANGLES):
            q = _on_cap_plane(top, axis, up, side, normal, r, 2 * math.pi * k / ANGLES)
            cap = _shift(q, -(tube.wall - 0.2), normal)
            bore = _shift(q, -(tube.wall + MARGIN), normal)
            if min(clearance(cap), clearance(bore)) > MARGIN:
                probes += 1
                assert parts[stay].inside(list(cap)), (r, k)
                assert not parts[stay].inside(list(bore)), (r, k)
    assert probes >= 2 * ANGLES, probes


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("stay", STAYS)
def test_butted_open_end(layout, stay):
    """FR-5a, PRD 6.3 3D conventions: a butted stay ends square at its top node with no
    cap, its bore open. At ss_overlap 12 each stay's end hangs 4 mm past the tube it joins.
    There, outside that tube by MARGIN: mid-wall points MARGIN short of the node plane are
    solid, and bore points half a wall short of it, where a cap would be, are empty. Nothing
    lies MARGIN past the node plane, at any angle."""
    frame, values, parts = _model(layout, ss_overlap=12.0, ss_top_style="butted")
    tube, _, top, axis, up, side = _stay_axes(frame, stay)
    clearance = _receivers(frame, values)[STAYS_JOIN[layout]]
    bore_radius = tube.od / 2 - tube.wall
    probes = 0
    for k in range(2 * ANGLES):
        phi = 2 * math.pi * k / (2 * ANGLES)
        wall = _across(top, axis, up, side, -MARGIN, tube.od / 2 - tube.wall / 2, phi)
        bores = [_across(top, axis, up, side, -tube.wall / 2, r, phi)
                 for r in (bore_radius - 2, bore_radius - 1)]
        if min(clearance(p) for p in [wall] + bores) > MARGIN:
            probes += 1
            assert parts[stay].inside(list(wall)), k
            assert not any(parts[stay].inside(list(p)) for p in bores), k
        for r in (0.0, bore_radius - 1, tube.od / 2 - tube.wall / 2):
            assert not parts[stay].inside(list(_across(top, axis, up, side, MARGIN, r, phi)))
    assert probes >= 3, probes


def test_butted_ignores_cap_angle():
    """FR-5a: the cap angle is ignored when the stays are butted: each butted stay has the
    same volume at ss_cap_angle 0 and 45, while a capped stay's volume changes with it (its
    cap, a wall thick normal to the plane, is thicker along the stay)."""
    for stay in STAYS:
        volumes = {(style, angle): _volume(_model("diamond", ss_top_style=style,
                                                  ss_cap_angle=angle)[2][stay])
                   for style in ("butted", "capped") for angle in (0.0, 45.0)}
        assert volumes["butted", 45.0] == pytest.approx(volumes["butted", 0.0], rel=1e-9)
        assert abs(volumes["capped", 45.0] - volumes["capped", 0.0]) > 1  # mm^3


@pytest.mark.parametrize("angle", [90.0, -90.0, 120.0, math.nan])
def test_cap_reach_refuses_an_angle_that_closes_nothing(angle):
    """FR-5a; errors never pass silently: a cap plane turned 90 degrees or more either way
    (or by no number at all) does not close the tube, so how far it reaches is not defined:
    a ValueError naming the cap angle, not a huge or NaN reach."""
    with pytest.raises(ValueError, match="cap angle"):
        solids.cap_reach(16.0, angle)


def test_unknown_stay_top_style_refused():
    """FR-5a; errors never pass silently: a seat stay top style other than capped or butted
    is a ValueError naming ss_top_style, not silently built as one of them."""
    with pytest.raises(ValueError, match="ss_top_style"):
        solids._stay_cap_angle({"ss_top_style": "fastback", "ss_cap_angle": 0.0})


def test_stay_receiver_is_the_layouts(monkeypatch):
    """FR-5a: the tube the seat stays join is defined once, by the layout
    (Layout.receiving_tube), for the solver, the warnings and the 3D model alike. The 3D
    stay receiver is the diamond's seat tube, and follows the layout when it is changed."""
    frame, values = solve(defaults()), defaults()
    receivers = solids._receivers(frame, values)
    assert receivers["stay receiver"] == receivers["seat_tube"]
    monkeypatch.setattr(LAYOUTS["diamond"], "receiving_tube", "top_tube")
    receivers = solids._receivers(frame, values)
    assert receivers["stay receiver"] == receivers["top_tube"]


def test_one_check_for_style_and_cap():
    """FR-5a; one obvious way: the 3D model and page 3 refuse an unknown top style, and the
    3D model a cap angle that closes nothing, by the core's own checks
    (sabcad.stay_tops), so with its words."""
    def refusal(call, *args) -> str:
        with pytest.raises(ValueError) as err:
            call(*args)
        return str(err.value)

    style = refusal(built_cap_angle, "fastback", 0.0)
    assert refusal(solids._stay_cap_angle, {"ss_top_style": "fastback",
                                            "ss_cap_angle": 0.0}) == style
    v = defaults()
    assert refusal(lambda: rear_views(
        solve(v), rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
        bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"],
        ss_top_style="fastback", ss_cap_angle=0.0,
        rear_dropout=v["rear_dropout"])) == style
    assert refusal(solids.cap_reach, 16.0, 90.0) == refusal(cap_offset, 16.0, 90.0)


@pytest.mark.parametrize("inset, reaches", [(-3.27, True), (0.5, False), (5.0, False)],
                         ids=["overhang", "default", "inside"])
def test_chainstays_clear_of_bb_shell_ends(inset, reaches):
    """PRD 6.3, 3D conventions; FR-5: no chainstay material lies within the BB shell radius
    beyond the shell's end faces (the visible defect of unmitred chainstays). What keeps
    that region clear depends on the chainstay inset at the shell face (FR-5):
    - overhang, cs_inset_bb -3.27 (about the old 48 mm spacing at the BB): the uncut
      chainstay reaches into the region, so the probe grid hits it and the check is not
      empty; the mitre to the shell's lengthened cylinder clears it;
    - the default 0.5 (PRD 5.2) and 5.0: the joint sits inside the face plane, so not even
      the uncut chainstay reaches the region; it is clear by placement, with nothing to
      cut there."""
    frame, values, parts = _model("diamond", cs_inset_bb=inset)
    radius = values["bb_shell_od"] / 2 - MARGIN
    end = values["bb_shell_width"] / 2
    uncut = _tube_solids(frame)
    hits = 0
    for name, sign in (("chainstay_l", 1), ("chainstay_r", -1)):
        for i in range(24):
            y = sign * (end + 0.25 + 0.5 * i)
            for k in range(16):
                angle = 2 * math.pi * k / 16
                for r in (radius / 3, 2 * radius / 3, radius):
                    p = [r * math.cos(angle), y, r * math.sin(angle)]
                    hits += uncut[name].inside(p)
                    assert not parts[name].inside(p), (name, p)
    assert (hits > 0) == reaches, hits


def test_overhanging_chainstay_follows_the_shell():
    """FR-5 (3D bullet), PRD 6.3 3D conventions: an overhanging chainstay is shown as
    mitred, not trimmed: past the shell's face plane its end follows the shell's round, as
    brazed. At cs_inset_bb -3.27, mid-wall points of each chainstay near the BB that lie
    past the face plane (by MARGIN) have no material inside the shell's lengthened
    cylinder (by MARGIN) and keep their material just outside it (within 2 mm), so nothing
    is cut flush at the face. And the stay's volume equals that of its tube minus only the
    shell's cylinder, lengthened along y: no other cut is made."""
    frame, values, parts = _model("diamond", cs_inset_bb=-3.27, **PLATES)
    n = frame.nodes
    bb = n["bb"]
    end = values["bb_shell_width"] / 2
    uncut = _tube_solids(frame)
    for name, near, sign in (("chainstay_l", "cs_bb_l", 1), ("chainstay_r", "cs_bb_r", -1)):
        tube = next(t for t in frame.tubes if t.name == name)
        assert near == tube.start
        inside, outside = [], []
        for i in range(300):  # 0.1 mm steps over the first 30 mm, all in the near half
            for k in range(ANGLES * 4):
                p = _wall_point(frame, tube, near, 0.1 * i, 2 * math.pi * k / (ANGLES * 4))
                if sign * (p[1] - bb[1]) - end <= MARGIN:
                    continue  # not past the face plane
                # Outside the shell's cylinder (an axis along y through bb), by hand.
                c = math.hypot(p[0] - bb[0], p[2] - bb[2]) - values["bb_shell_od"] / 2
                if c < -MARGIN:
                    inside.append(p)
                elif MARGIN < c < 2.0:
                    outside.append(p)
        assert inside and outside, (name, len(inside), len(outside))
        assert not any(parts[name].inside(list(p)) for p in inside), name
        assert all(parts[name].inside(list(p)) for p in outside), name
        length = math.dist(n[tube.start], n[tube.end])
        half = values["bb_shell_width"] / 2
        shell = solids._rod((bb[0], bb[1] - half, bb[2]), (bb[0], bb[1] + half, bb[2]),
                            values["bb_shell_od"], beyond=length)
        mitred = uncut[name] - shell
        assert _volume(parts[name]) == pytest.approx(_volume(mitred), rel=1e-6), name
        assert _volume(mitred) < _volume(uncut[name]) - 1, name  # the mitre does cut


@pytest.mark.parametrize("layout, changes", [
    ("diamond", {}), ("hellenic", {}), ("diamond", {"seat_tube_extension": 200.0})])
def test_mitre_only_at_joint(layout, changes):
    """PRD 6.3, 3D conventions: a mitre removes only what lies inside its receiver: every
    mid-wall point of a mitred tube outside all its receivers (by MARGIN) keeps its
    material along the whole tube, e.g. the top tube past the seat tube and its extension
    (also with a 200 mm extension, so the seat tube runs far above the joint)."""
    frame, values, parts = _model(layout, **PLATES, **changes)
    receivers = _receivers(frame, values)
    joints = _joints(layout)
    for name in {j[0] for j in joints}:
        tube = next(t for t in frame.tubes if t.name == name)
        cuts = [receivers[r] for t, _, r in joints if t == name]
        length = math.dist(frame.nodes[tube.start], frame.nodes[tube.end])
        for i in range(1, int(length / 10)):
            for k in range(6):
                p = _wall_point(frame, tube, tube.start, 10 * i, 2 * math.pi * k / 6)
                if all(c(p) > MARGIN for c in cuts):
                    assert parts[name].inside(list(p)), (name, 10 * i, k)


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_export_defaults(layout, tmp_path):
    """FR-12, PRD 6.3: the mitred default frame of each layout writes an STL that passes
    the STL check."""
    _, values, _ = _model(layout)
    path = tmp_path / f"{layout}.stl"
    export_stl(solve(values), values, path)
    check_stl(path)


# --- FR-12, FR-16: STL export -------------------------------------------------------------


def test_export_hw1(tmp_path):
    """FR-8 to FR-12: the HW-1 STL is written and passes the STL check; its x extent runs
    from the rear plate's rear edge to the front plate's front edge, from the hand-worked
    axle positions (within 1 mm). Pinned to the plate dropouts, whose extent that is."""
    path = tmp_path / "HW-1.stl"
    values = dict(VALUES, **PLATES)
    export_stl(solve(values), values, path)
    check_stl(path)
    xs = [v[0] for v in _stl_vertices(path)]
    rear_x = HW1["nodes"]["rear_axle"][0] - PLATE_LENGTH / 2
    front_x = HW1["nodes"]["front_axle"][0] + PLATE_LENGTH / 2
    assert (min(xs), max(xs)) == pytest.approx((rear_x, front_x), abs=1.0)
    assert sorted(os.listdir(tmp_path)) == ["HW-1.stl"]  # no temp file left behind


def test_stl_bytes_built_in_memory(tmp_path):
    """FR-12, FR-16: the STL is rendered to checked bytes before any
    output is written; its scratch folder is removed and nothing is left behind."""
    data = solids.stl_bytes(solve(VALUES), VALUES, tmp_path)
    assert os.listdir(tmp_path) == []
    path = tmp_path / "copy.stl"
    path.write_bytes(data)
    check_stl(path)


def test_stl_bytes_silent_failure_is_error(tmp_path, monkeypatch):
    """FR-12: an export that writes nothing is an OutputError while building, and no
    scratch file is left behind."""
    monkeypatch.setattr(solids, "export", lambda *args, **kwargs: None)
    with pytest.raises(OutputError):
        solids.stl_bytes(solve(VALUES), VALUES, tmp_path)
    assert os.listdir(tmp_path) == []


def test_export_replaces_old(tmp_path):
    """FR-16: a good export replaces the previous file of the same name."""
    path = tmp_path / "HW-1.stl"
    path.write_bytes(b"old")
    export_stl(solve(VALUES), VALUES, path)
    check_stl(path)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores a read-only folder's mode")
def test_export_failure_keeps_old(tmp_path):
    """FR-16: when the folder is read-only the export raises
    OSError and the old STL is left intact."""
    path = tmp_path / "HW-1.stl"
    path.write_bytes(b"old stl")
    tmp_path.chmod(0o555)
    try:
        with pytest.raises(OSError):
            export_stl(solve(VALUES), VALUES, path)
    finally:
        tmp_path.chmod(0o755)
    assert path.read_bytes() == b"old stl"
    assert sorted(os.listdir(tmp_path)) == ["HW-1.stl"]


def test_export_silent_failure_is_error(tmp_path, monkeypatch):
    """FR-12, FR-16: PythonSCAD's export() reports failure only on stderr; an export that
    writes nothing is an OutputError and the old STL is left intact."""
    path = tmp_path / "HW-1.stl"
    path.write_bytes(b"old stl")
    monkeypatch.setattr(solids, "export", lambda *args, **kwargs: None)
    with pytest.raises(OutputError):
        export_stl(solve(VALUES), VALUES, path)
    assert path.read_bytes() == b"old stl"
    assert sorted(os.listdir(tmp_path)) == ["HW-1.stl"]


# --- FR-11: dropout plates and tube ends ----------------------------------------------------
#
# Each tang style's plate is the union of convex pieces minus the slot (and the hanger's eye),
# extruded across the plate's thickness; a stay or blade with a tang style ends at its tang.
# Probes sit at plate mid-thickness (inside() on the plate part), in the side plane.

# Every part's volume (mm^3), bounding box minimum corner and size at the defaults with
# rear_dropout and front_dropout "plate", measured from part_solids at the commit before the
# dropout styles were built (a read-only script: solve, part_solids, then _volume and _box of
# each part).
PARTS_BEFORE_DROPOUT_STYLES = {
    ('diamond', 'bb_shell'): (76899.76719882786, (-19.0, -34.0, -19.0), (38.0, 68.0, 38.0)),
    ('diamond', 'chainstay_l'): (21749.005524775068, (-416.389457718025, 11.139449688532505, -8.380536754184691), (403.0414955143858, 70.37904883724123, 89.32750910082554)),
    ('diamond', 'chainstay_r'): (21749.00552477529, (-416.389457718025, -81.51849852577374, -8.380536754184693), (403.0414955143858, 70.37904883724123, 89.32750910082554)),
    ('diamond', 'crown'): (57240.00000000093, (423.46174747342917, -47.7, 381.7165117677407), (34.71203537635358, 95.4, 28.291640157151505)),
    ('diamond', 'down_tube'): (50902.301067553904, (-4.362638376634692, -15.9, -3.4999161036551136), (423.227696117263, 31.8, 451.19964101752527)),
    ('diamond', 'dropout_front_l'): (7200.000000000044, (574.0126551295797, 50.0, 55.0), (40.0, 6.0, 30.0)),
    ('diamond', 'dropout_front_r'): (7199.999999999952, (574.0126551295797, -56.0, 55.0), (40.0, 6.0, 30.0)),
    ('diamond', 'dropout_rear_l'): (7199.999999999917, (-434.1255848169731, 67.5, 55.0), (40.0, 6.0, 30.0)),
    ('diamond', 'dropout_rear_r'): (7200.000000000077, (-434.1255848169731, -73.5, 55.0), (40.0, 6.0, 30.0)),
    ('diamond', 'fork_blade_l'): (24281.94314078808, (433.2449485513873, 23.21666591399976, 64.60653721375189), (172.28199584768413, 42.463707762398755, 346.1598225817642)),
    ('diamond', 'fork_blade_r'): (24281.943140789164, (433.2449485513873, -65.68037367639847, 64.60653721375189), (172.28199584768413, 42.46370776239871, 346.1598225817642)),
    ('diamond', 'head_tube'): (15349.880205078996, (373.6379947795517, -18.0, 411.2232693060608), (77.50041379911818, 36.0, 144.27252407881957)),
    ('diamond', 'seat_stay_l'): (18467.086878662587, (-420.7972022345058, 7.991757705484425, 65.49134237794993), (282.7448258142838, 70.44880428454192, 412.38816944580265)),
    ('diamond', 'seat_stay_r'): (18467.086878667003, (-420.7972022345058, -78.44056199002635, 65.49134237794993), (282.7448258142838, 70.44880428454192, 412.38816944580265)),
    ('diamond', 'seat_tube'): (40913.43712371287, (-171.5558785605493, -14.3, 7.743343483974723), (181.5871626270277, 28.6, 512.8421401135995)),
    ('diamond', 'steerer'): (30331.36328523484, (367.88639405859533, -14.3, 400.95395398970624), (83.4413093422819, 28.6, 181.9301720048415)),
    ('diamond', 'top_tube'): (36556.022015449395, (-152.03328645582312, -14.3, 484.1143915134553), (538.3054941043138, 28.6, 59.70821373476679)),
    ('hellenic', 'bb_shell'): (76899.76719882786, (-19.0, -34.0, -19.0), (38.0, 68.0, 38.0)),
    ('hellenic', 'chainstay_l'): (21749.005524775068, (-416.389457718025, 11.139449688532505, -8.380536754184691), (403.0414955143858, 70.37904883724123, 89.32750910082554)),
    ('hellenic', 'chainstay_r'): (21749.00552477529, (-416.389457718025, -81.51849852577374, -8.380536754184693), (403.0414955143858, 70.37904883724123, 89.32750910082554)),
    ('hellenic', 'crown'): (57240.00000000093, (423.46174747342917, -47.7, 381.7165117677407), (34.71203537635358, 95.4, 28.291640157151505)),
    ('hellenic', 'down_tube'): (50902.301067553904, (-4.362638376634692, -15.9, -3.4999161036551136), (423.227696117263, 31.8, 451.19964101752527)),
    ('hellenic', 'dropout_front_l'): (7200.000000000044, (574.0126551295797, 50.0, 55.0), (40.0, 6.0, 30.0)),
    ('hellenic', 'dropout_front_r'): (7199.999999999952, (574.0126551295797, -56.0, 55.0), (40.0, 6.0, 30.0)),
    ('hellenic', 'dropout_rear_l'): (7199.999999999917, (-434.1255848169731, 67.5, 55.0), (40.0, 6.0, 30.0)),
    ('hellenic', 'dropout_rear_r'): (7200.000000000077, (-434.1255848169731, -73.5, 55.0), (40.0, 6.0, 30.0)),
    ('hellenic', 'fork_blade_l'): (24281.94314078808, (433.2449485513873, 23.21666591399976, 64.60653721375189), (172.28199584768413, 42.463707762398755, 346.1598225817642)),
    ('hellenic', 'fork_blade_r'): (24281.943140789164, (433.2449485513873, -65.68037367639847, 64.60653721375189), (172.28199584768413, 42.46370776239871, 346.1598225817642)),
    ('hellenic', 'head_tube'): (15349.880205078996, (373.6379947795517, -18.0, 411.2232693060608), (77.50041379911818, 36.0, 144.27252407881957)),
    ('hellenic', 'seat_stay_l'): (21985.89218854353, (-420.14488223164426, 7.86818350687133, 64.68774188973731), (393.9063052085694, 70.59253047868958, 445.24129129791095)),
    ('hellenic', 'seat_stay_r'): (21985.892188537906, (-420.14488223164426, -78.46071398556091, 64.68774188973731), (393.9063052085694, 70.5925304786896, 445.24129129791095)),
    ('hellenic', 'seat_tube'): (40913.43712371287, (-171.5558785605493, -14.3, 7.743343483974723), (181.5871626270277, 28.6, 512.8421401135995)),
    ('hellenic', 'steerer'): (30331.36328523484, (367.88639405859533, -14.3, 400.95395398970624), (83.4413093422819, 28.6, 181.9301720048415)),
    ('hellenic', 'top_tube'): (36556.022015449395, (-152.03328645582312, -14.3, 484.1143915134553), (538.3054941043138, 28.6, 59.70821373476679)),
}

# (end, style) -> (slot width, slot direction in degrees from straight down, + forward), the
# constants of the PRD FR-11 table.
SLOTS = {("rear", "vertical_hanger"): (10.0, 15.0), ("rear", "vertical"): (10.0, 15.0),
         ("rear", "track"): (10.0, -90.0), ("front", "vertical"): (9.0, 30.0)}
TANG_STYLES = list(SLOTS)
TANG_TUBES_OF = {"rear": ("chainstay_l", "chainstay_r", "seat_stay_l", "seat_stay_r"),
                 "front": ("fork_blade_l", "fork_blade_r")}
SIDES = (("l", 1), ("r", -1))


def _styled(layout, end, style, **changes):
    """(frame, values, parts) with `style` at `end` and the other end at its default."""
    key = "rear_dropout" if end == "rear" else "front_dropout"
    return _model(layout, **{key: style}, **changes)


def _plate_point(values, end, sign, x, z):
    """The model point at (x, z) in the side plane, at mid-thickness of the plate at `end`
    on the side `sign` (+1 left)."""
    old = values["rear_old"] if end == "rear" else values["front_old"]
    return [x, sign * (old / 2 + values["dropout_thickness"] / 2), z]


def _slot_frame(frame, end, style):
    """(closed-end centre, unit direction along the slot) in (x, z), from the core's
    constants (sabcad.dropouts.slot_segment)."""
    closed, _ = slot_segment(end, style, frame)
    return closed, direction(SLOTS[end, style][1])


@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_plate_faces(end, style):
    """FR-11: with every tang style, both plates at the axle span y from O.L.D./2 to
    O.L.D./2 + dropout_thickness, as the plates do."""
    _, values, parts = _styled("diamond", end, style)
    old = values["rear_old"] if end == "rear" else values["front_old"]
    for side, sign in SIDES:
        low, size = _box(parts[f"dropout_{end}_{side}"])
        inner, outer = sorted((abs(low[1]), abs(low[1] + size[1])))
        assert (inner, outer) == pytest.approx(
            (old / 2, old / 2 + values["dropout_thickness"]), abs=0.01), side
        assert (low[1] + size[1] / 2) * sign > 0, side


@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_slot_open(end, style):
    """FR-11: the axle slot's centre line is empty from its closed-end centre to 30 mm out;
    with `track` it is empty 9 mm each side of the axle along it (the axle sits at
    mid-travel), on both plates."""
    frame, values, parts = _styled("diamond", end, style)
    (cx, cz), (dx, dz) = _slot_frame(frame, end, style)
    points = [(cx + s * dx, cz + s * dz) for s in range(31)]
    if style == "track":
        ax, _, az = frame.nodes["rear_axle"]
        points += [(ax + s * dx, az + s * dz) for s in range(-9, 10)]
    for side, sign in SIDES:
        plate = parts[f"dropout_{end}_{side}"]
        for x, z in points:
            assert not plate.inside(_plate_point(values, end, sign, x, z)), (side, x, z)


@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_material_beside_slot(end, style):
    """FR-11: the slot is its width wide and no wider: 8 mm along it from its closed-end
    centre, 1.5 mm past each edge, the plate is solid."""
    frame, values, parts = _styled("diamond", end, style)
    (cx, cz), (dx, dz) = _slot_frame(frame, end, style)
    across = SLOTS[end, style][0] / 2 + 1.5
    for side, sign in SIDES:
        plate = parts[f"dropout_{end}_{side}"]
        for k in (1, -1):
            x, z = cx + 8 * dx - k * across * dz, cz + 8 * dz + k * across * dx
            assert plate.inside(_plate_point(values, end, sign, x, z)), (side, k)


@pytest.mark.parametrize("style", ["vertical_hanger", "vertical", "track"])
def test_hanger_right_only(style):
    """FR-11: the derailleur hanger is on the right (drive side, -y) rear plate of
    `vertical_hanger` only. Its eye is 25 mm from the axle, 30 degrees behind straight down:
    the eye centre is empty (the M10 hole); a ring point 6.5 mm from the eye, away from the
    axle, is solid (boss radius 8); a neck point 15 mm from the axle toward the eye is
    solid. The ring point is empty on the left plate, and on the right plate with
    `vertical` or `track`."""
    frame, values, parts = _styled("diamond", "rear", style)
    ax, _, az = frame.nodes["rear_axle"]
    ex, ez = direction(-30.0)
    eye = (ax + 25 * ex, az + 25 * ez)
    ring = (eye[0] + 6.5 * ex, eye[1] + 6.5 * ez)
    neck = (ax + 15 * ex, az + 15 * ez)
    right, left = parts["dropout_rear_r"], parts["dropout_rear_l"]
    assert not right.inside(_plate_point(values, "rear", -1, *eye))
    assert not left.inside(_plate_point(values, "rear", 1, *ring))
    if style == "vertical_hanger":
        assert right.inside(_plate_point(values, "rear", -1, *ring))
        assert right.inside(_plate_point(values, "rear", -1, *neck))
    else:
        assert not right.inside(_plate_point(values, "rear", -1, *ring))


def _tube_axis(frame, name):
    """(dropout node, unit axis toward the far node, od) of the stay or blade `name`."""
    tube = next(t for t in frame.tubes if t.name == name)
    node, far = frame.nodes[tube.end], frame.nodes[tube.start]
    return node, _unit(_sub(far, node)), tube.od


@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_tube_cut_back(end, style):
    """FR-11, 3D conventions: each stay or blade ends at its tang. Probed on the tube's
    wall at the mid-wall radius, 8 angles (never on the axis: the bore leaves it empty):
    from the dropout node to 0.5 mm short of the tube end the wall is empty, and 1 mm past
    the tube end it is solid. The cut is in the tube's own part."""
    frame, _, parts = _styled("diamond", end, style)
    for name in TANG_TUBES_OF[end]:
        tube = next(t for t in frame.tubes if t.name == name)
        distance = math.dist(frame.nodes[tube.end], tube_end(frame, name))
        for k in range(8):
            angle = 2 * math.pi * k / 8
            for s in range(int(distance - 0.5) + 1):
                p = _wall_point(frame, tube, tube.end, s, angle)
                assert not parts[name].inside(list(p)), (name, s, k)
            p = _wall_point(frame, tube, tube.end, distance + 1, angle)
            assert parts[name].inside(list(p)), (name, k)


def _plate_on_cylinder(frame, values, parts, name):
    """The first plate point found on the cylinder of OD/2 + 0.05 about the tube `name`'s
    axis, from its tube end to 0.5 mm more than the tang radius into the tube, in steps of
    0.25 mm at 72 angles, only at points between the plate's faces (0.05 mm either way); None
    when there is none."""
    end = "rear" if name.startswith(("chainstay", "seat_stay")) else "front"
    old = values["rear_old"] if end == "rear" else values["front_old"]
    _, axis, od = _tube_axis(frame, name)
    start = tube_end(frame, name)
    side = _unit(_cross(axis, (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)))
    other = _cross(axis, side)
    radius = tang_radius(frame, name, old=old, thickness=values["dropout_thickness"])
    plate = parts[f"dropout_{end}_{name[-1]}"]
    sign = 1 if name.endswith("_l") else -1
    low, high = old / 2 - 0.05, old / 2 + values["dropout_thickness"] + 0.05
    for i in range(int((radius + 0.5) / 0.25) + 1):
        for k in range(72):
            a = 2 * math.pi * k / 72
            p = [c + 0.25 * i * ax + (od / 2 + 0.05) * (math.cos(a) * e1 + math.sin(a) * e2)
                 for c, ax, e1, e2 in zip(start, axis, side, other)]
            if not low <= p[1] * sign <= high:
                continue  # the plate cannot be here, so asking the mesh would find nothing
            if plate.inside(p):
                return name, i * 0.25, k
    return None


@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_plate_carries_tang(end, style):
    """FR-11: the plate reaches into each cut-back stay or blade: at mid-thickness the plate
    is solid at the tang's centre (the side projection of the tube end) and half a tang
    radius from it toward the dropout node, on both plates, so a plate that dropped its tang
    would leave the tube end unsupported."""
    frame, values, parts = _styled("diamond", end, style)
    old = values["rear_old"] if end == "rear" else values["front_old"]
    for name in TANG_TUBES_OF[end]:
        node, axis, _ = _tube_axis(frame, name)
        centre = tube_end(frame, name)
        radius = tang_radius(frame, name, old=old, thickness=values["dropout_thickness"])
        run = math.hypot(axis[0], axis[2])
        toward = (-axis[0] / run, -axis[2] / run)  # in the side plane, toward the node
        sign = 1 if name.endswith("_l") else -1
        plate = parts[f"dropout_{end}_{name[-1]}"]
        for back in (0.0, radius / 2):
            x, z = centre[0] + back * toward[0], centre[2] + back * toward[1]
            assert plate.inside(_plate_point(values, end, sign, x, z)), (name, back)


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("end, style", TANG_STYLES)
def test_hidden_tang(layout, end, style):
    """FR-11 (the tang stays hidden inside its tube): at the defaults no plate point lies
    on the cylinder of OD/2 + 0.05 about the tube's axis, from the tube end to the tang
    radius + 0.5 mm into the tube, so no plate shows through a stay or blade."""
    frame, values, parts = _styled(layout, end, style)
    for name in TANG_TUBES_OF[end]:
        assert _plate_on_cylinder(frame, values, parts, name) is None, name


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("cs, ss", [(135.0, 147.0), (147.0, 135.0)])
def test_hidden_tang_at_plate_faces(layout, cs, ss):
    """FR-11, FR-5 (a stay end may lie anywhere within its plate): with a stay end at a
    plate face (cs 135 with ss 147, and cs 147 with ss 135, O.L.D. 135, thickness 6), the
    tang is still hidden for every chainstay and seat stay, both sides, whose hidden limit
    is above 2.0 mm, limit-bound or not; every radius is at least 2.0. The only one with a
    limit of 0 (shown by design) is the seat stay at ss 135."""
    frame, values, parts = _model(layout, cs_spacing_dropout=cs, ss_spacing_dropout=ss)
    thickness, old = values["dropout_thickness"], values["rear_old"]
    skipped = []
    for name in TANG_TUBES_OF["rear"]:
        _, axis, od = _tube_axis(frame, name)
        offset = abs(abs(tube_end(frame, name)[1]) - plate_mid(old, thickness))
        limit = hidden_limit(od, offset, thickness, abs(axis[1]))
        assert tang_radius(frame, name, old=old, thickness=thickness) >= 2.0
        if limit <= 2.0:
            skipped.append(name)
            continue
        assert _plate_on_cylinder(frame, values, parts, name) is None, name
    assert set(skipped) == (set() if ss == 147.0 else {"seat_stay_l", "seat_stay_r"})


@pytest.mark.parametrize("stays", ["straight", "tapered"])
@pytest.mark.parametrize("layout, name", list(PARTS_BEFORE_DROPOUT_STYLES))
def test_plate_style_unchanged(layout, name, stays):
    """FR-11: with rear_dropout and front_dropout "plate" every part's volume and bounding
    box are those measured before the styles were built (PARTS_BEFORE_DROPOUT_STYLES), within
    1e-6 relative: the plate keeps today's block and the stays run to their nodes. That model
    was straight. With the default (tapered) stays, a stay's volume is that less what its
    taper removes (`_taper_delta`, from the inputs) and its box lies inside the straight
    one's; every other part is as measured."""
    tapered = stays == "tapered"
    # Measured at a seat stay offset of 25, then the default: pinned.
    _, values, parts = _model(layout, seat_stay_offset=25.0, **PLATES,
                              **({} if tapered else STRAIGHT_STAYS))
    volume, low, size = PARTS_BEFORE_DROPOUT_STYLES[layout, name]
    base = name.rsplit("_", 1)[0]
    stay = tapered and base in ("chainstay", "seat_stay")
    if stay:
        volume += _taper_delta(values, base)
    assert _volume(parts[name]) == pytest.approx(volume, rel=1e-6)
    got_low, got_size = _box(parts[name])
    if stay:  # the narrower dropout end only removes material
        assert all(g >= w - 1e-6 for g, w in zip(got_low, low))
        assert all(g + gs <= w + ws + 1e-6
                   for g, gs, w, ws in zip(got_low, got_size, low, size))
        return
    assert got_low == pytest.approx(low, rel=1e-6, abs=1e-6)
    assert got_size == pytest.approx(size, rel=1e-6, abs=1e-6)


@pytest.mark.parametrize("style", ["vertical_hanger", "vertical", "track", "plate"])
def test_drawn_outline_matches_3d(style):
    """FR-19, FR-11, FR-22 (the drawing is the 3D shape): every outline segment of page 3's
    dropout view, sampled at 3 points, and the eye hole's circle, sampled at 8, has the
    drive-side rear plate on exactly one side of it, 0.1 mm either way along its normal,
    at the plate's mid-plane."""
    from sabcad.drawing.primitives import Circle, Line
    frame, values, parts = _model("diamond", rear_dropout=style)
    view = rear_views(frame, rear_old=values["rear_old"],
                      dropout_thickness=values["dropout_thickness"],
                      bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"],
                      ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
                      rear_dropout=style)[0]
    [outline] = [i.items for i in view.items if i.tag == "OutlineDropoutSide"]
    plate = parts["dropout_rear_r"]

    def sides(p, n):
        return [plate.inside(_plate_point(values, "rear", -1, p[0] + s * 0.1 * n[0],
                                          p[1] + s * 0.1 * n[1])) for s in (1, -1)]

    samples, slivers = 0, 0.0
    for item in outline:
        if isinstance(item, Line):
            dx, dy = item.b[0] - item.a[0], item.b[1] - item.a[1]
            length = math.hypot(dx, dy)
            if length < 0.2:  # a sliver where an arc meets a slot's edge: 0.1 mm across it
                slivers += length  # reaches past its corners, so it is not probed
                continue
            for t in (0.25, 0.5, 0.75):
                p = (item.a[0] + t * dx, item.a[1] + t * dy)
                assert sum(sides(p, (-dy / length, dx / length))) == 1, (style, p)
                samples += 1
        else:
            assert isinstance(item, Circle)
            for k in range(8):
                n = (math.cos(2 * math.pi * k / 8), math.sin(2 * math.pi * k / 8))
                p = (item.centre[0] + item.r * n[0], item.centre[1] + item.r * n[1])
                assert sum(sides(p, n)) == 1, (style, "eye", k)
                samples += 1
    assert samples >= 12  # not vacuous: the plate style's four edges, 3 samples each, at least
    assert slivers < 0.5  # and little of the outline is left unprobed
