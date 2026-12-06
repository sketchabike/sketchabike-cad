# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The 3D body of a bent tube is swept along its center line (curves plan, Task 5; PRD 5.2,
3D conventions, FR-8, FR-12).

The oracles do not use the sweep code: a bent tube's volume is its cross-section area times
its developed length (Pappus; with a taper, the integral of the area along it), its extents
are the drawings' (the 2D outlines are built from the same center line by different code),
and the straight designs' STLs are pinned by SHA-256 of their facets (see `stl_digest`).
"""

import hashlib
import math
import re
from pathlib import Path

import pytest
from dropout_frames import STRAIGHT_STAYS
from test_curve_drawing import ALL, CS, CS2, SS, _group, make, side_of
from test_solids import _box, _volume

from straight import straight_defaults
from sabcad.solve import solve
from sabcad.tube_shape import Bend, center_line
from sabcad_3d.solids import FN, part_solids, stl_bytes, tube_solid
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.pythonscad

FACET = math.sin(2 * math.pi / FN) * FN / (2 * math.pi)  # 48-gon area / circle area

def stl_digest(data: bytes) -> str:
    """SHA-256 of an ASCII STL's facets, independent of their order: the 3D engine writes the
    same facets in an order that depends on the designs it built before in the process (the
    facet sets are identical, bit for bit), so each facet is written from its least vertex,
    and the facets are sorted."""
    nums = [c for m in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data) for c in m]
    facets = []
    for i in range(0, len(nums), 9):
        vertices = [tuple(nums[i + j:i + j + 3]) for j in (0, 3, 6)]
        k = vertices.index(min(vertices))
        facets.append(b" ".join(c for v in vertices[k:] + vertices[:k] for c in v))
    return hashlib.sha256(b"\n".join(sorted(facets))).hexdigest()


# Re-recorded for the flat crown (FR-10), which changes the crown and the blades only
# (tests/test_crown.py: every other part is facet for facet as before).
# `stl_digest` of designs with no bend, at a seat stay offset of 25 (then the default). The
# first recording was the byte SHA-256 taken at bd3dd3a, before the sweep; these are the same
# STLs (a fresh process gives the same bytes), in the order-free form.
STRAIGHT_STL_SHA256 = {
    "default": ("255334da771bbcabed07600884fcb0b9e600a75ca42fcb24158fb90b284eff89", {}),
    "straight_stays": ("3f1d1e3a6e92bbcc4a709db2348d1d0833aa75406014af924e593666c5a5715d",
                       STRAIGHT_STAYS),
    "capped": ("7e69baf2843c56a609568b072adad86bc73a46b7ff002c9f14e5b02a5d9c7fa5",
               dict(ss_top_style="capped", ss_cap_angle=20.0)),
    "butted": ("9f86ea5c0a99bfe388d10d75d5f68467703d445093f563971c495180a1a2d12a",
               dict(ss_top_style="butted", ss_cap_angle=25.0, ss_overlap=4.0)),
    "track_plate": ("feacd2a910f98a5ca1ca03740d17746d44b85b3b19a6c169bc801b0b96309014",
                    dict(rear_dropout="track", front_dropout="plate")),
    "hellenic": ("f7f797f083c68b9b9b297fcb4a4899871dde56b6c638c0305d81e0d662699ccc",
                 dict(layout="hellenic")),
}


@pytest.mark.parametrize("name", list(STRAIGHT_STL_SHA256))
def test_straight_stl_unchanged(name, tmp_path):
    """FR-5 straight invariance: with every offset 0 the STL is byte for byte what it was
    before bent tubes (a straight tube keeps its cylinder and cone path)."""
    digest, changes = STRAIGHT_STL_SHA256[name]
    # Recorded at a seat stay offset of 25, then the default: pinned.
    values = dict(straight_defaults(), seat_stay_offset=25.0, **changes)
    assert stl_digest(stl_bytes(solve(values), values, tmp_path)) == digest


# ---- volume by Pappus ----------------------------------------------------------------------


def _shell_volume(path_length, od, wall, taper=None):
    """pi/4 (d^2 - (d - 2 wall)^2) integrated over the developed length (midpoint rule), the
    diameter d at distance s from the dropout end being the profile's: `taper` is
    (taper_od, taper_length) at the dropout end, reaching `od` there."""
    n = 20000
    total = 0.0
    for i in range(n):
        s = (i + 0.5) * path_length / n
        d = od if taper is None else taper[0] + (od - taper[0]) * min(s, taper[1]) / taper[1]
        total += math.pi / 4 * (d * d - (d - 2 * wall) ** 2)
    return total * path_length / n


def _bent_tube(bends, taper=None, chord=600.0):
    """(solid, path) of a hollow tube 16 mm OD, 0.8 wall, from a dropout end at the origin to
    a far end `chord` along x, bent by `bends`; the bend planes are +y (0 deg) and +z."""
    path = center_line((0.0, 0.0, 0.0), (chord, 0.0, 0.0), bends, (0.0, 1.0, 0.0),
                       (0.0, 0.0, 1.0))
    solid = tube_solid((chord, 0.0, 0.0), (0.0, 0.0, 0.0), 16.0, 0.8,
                       taper=None if taper is None else (False, taper[0], taper[1], 0.0),
                       path=path)
    return solid, path


SHALLOW = [Bend(300.0, 60.0, 0.0, 600.0)]
S_BEND = [Bend(200.0, 40.0, 0.0, 300.0), Bend(420.0, 30.0, 90.0, 250.0)]


@pytest.mark.parametrize("bends", [SHALLOW, S_BEND], ids=["shallow", "s-bend"])
@pytest.mark.parametrize("taper", [None, (12.5, 250.0)], ids=["plain", "tapered"])
def test_bent_tube_volume_is_area_times_developed_length(bends, taper):
    """Pappus (PRD 5.2): a bent tube's volume is its shell area times its developed length,
    within 0.5 %, and within the 48-facet tolerance (0.1 %) once the facets' area is
    counted. Ends are cut square to the legs, so nothing else is added or removed. The
    shallow bend's developed length is 1.4 % over its chord, which a straight rod misses."""
    solid, path = _bent_tube(bends, taper)
    expected = _shell_volume(path.length, 16.0, 0.8, taper)
    assert path.length > 1.01 * 600.0 or bends is S_BEND
    assert _volume(solid) == pytest.approx(expected, rel=0.005)
    assert _volume(solid) == pytest.approx(expected * FACET, rel=0.001)


def test_bent_tube_ends_are_full_rounds():
    """FR-5a, FR-11: the sweep follows the end legs, so each end is a full ring, square to
    its leg: the slab 0.5 mm inside the end has the area of a straight tube's."""
    solid, path = _bent_tube(S_BEND)
    ring = math.pi / 4 * (16.0**2 - 14.4**2) * FACET
    slab = solid & _slab_near((0.0, 0.0, 0.0), path.start_tangent)
    assert _volume(slab) == pytest.approx(ring * 0.5, rel=0.002)


def _slab_near(point, direction, thickness=0.5):
    """The slab `thickness` mm deep from `point` along `direction`, 100 mm square."""
    from pythonscad import cube
    slab = cube([100, 100, thickness]).translate([-50, -50, 0])
    tilt = math.degrees(math.atan2(math.hypot(direction[0], direction[1]), direction[2]))
    heading = math.degrees(math.atan2(direction[1], direction[0]))
    return slab.rotate([0, tilt, heading]).translate(list(point))


# ---- extents against the drawings ----------------------------------------------------------


# Plate dropouts: the tubes end at their nodes, as the drawings' outlines do (a tang style
# stops the tube 30 to 35 mm short of its node, which the outlines do not show as a stop).
PLATES = dict(rear_dropout="plate", front_dropout="plate")


def _extent(points, axis):
    values = [p[axis] for p in points]
    return min(values), max(values)


def _outline_points(items):
    pts = []
    for i in items:
        for a in ("a", "b"):
            if hasattr(i, a):
                pts.append(getattr(i, a))
        if hasattr(i, "points"):
            pts += list(i.points)
    return pts


# Per tube: the side view's outline and the extents to compare, (axis, 0 for the low end or 1 for
# the high); x and z, which the side view shows (y, across the frame, was compared with the plan,
# which the along views replaced: they draw in the stays' own planes). A joint end differs by design: the drawing runs a stay through
# to its node, where the solid is mitered into the seat tube, capped, or cut by the crown, so
# the extents at that end are left out. Plate dropouts end the tubes at their nodes.
EXTENTS = {
    "chainstay_l": ("OutlineChainstay", [(0, 0), (0, 1), (2, 0), (2, 1)]),
    "seat_stay_l": ("OutlineSeatStay", [(0, 0), (2, 0)]),
    "fork_blade_l": ("OutlineForkBlade", [(0, 1), (2, 0)]),
}


@pytest.mark.parametrize("name", list(EXTENTS))
def test_stl_extents_equal_the_drawings(name):
    """FR-18, FR-19: a bent tube's solid fills its drawn outline: its x and z extents are the
    side view's (a bend in the side plane shows). The drawing is built
    from the center line with 1 degree steps; the 3-degree rings and the 48 facets are inside
    0.15 mm of it. The straight chord would miss the bend's apex by its offset (35 mm and
    more here)."""
    tag, wanted = EXTENTS[name]
    frame, values = make(**ALL, **PLATES)
    low, size = _box(part_solids(frame, values)[name])
    side = _outline_points(_group(side_of(frame, values), tag))
    for axis, high in wanted:
        drawn = _extent(side, 0 if axis == 0 else 1)[high]
        assert low[axis] + size[axis] * high == pytest.approx(drawn, abs=0.15), (axis, high)


# ---- the whole design -----------------------------------------------------------------------


def test_all_bent_design_exports_a_checked_stl(tmp_path):
    """FR-12: a design with every tube bent twice renders to an STL that passes check_stl,
    with each left tube and its mirror of one volume."""
    values = dict(straight_defaults(), **ALL, **{
        "fork_blade_bend2_pos": 150.0, "fork_blade_bend2_offset": -8.0,
        "fork_blade_bend2_plane": 90.0, "fork_blade_bend2_radius": 150.0,
        "seat_stay_bend2_pos": 400.0, "seat_stay_bend2_offset": -10.0,
        "seat_stay_bend2_plane": 90.0, "seat_stay_bend2_radius": 200.0})
    data = stl_bytes(solve(values), values, tmp_path)
    out = tmp_path / "bent.stl"
    out.write_bytes(data)
    check_stl(out)
    parts = part_solids(solve(values), values)
    for base in ("chainstay", "seat_stay", "fork_blade"):
        left, right = _volume(parts[base + "_l"]), _volume(parts[base + "_r"])
        assert left > 0, base
        assert right == pytest.approx(left, rel=1e-4), base  # one input set, mirrored (FR-5)
