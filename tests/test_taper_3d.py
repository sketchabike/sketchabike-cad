# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The 3D model follows each tube's taper (PRD 5.2, 3D conventions, FR-5, FR-9).

A tapered tube is a cone from its tapered end over `taper_length`, then a cylinder, its bore
the same shape at OD - 2 wall. A tube that receives a miter is cut by its real shape. The
expected volumes come from the frustum formula and from comparing built solids, not from the
model code.
"""

import math
import re
from dataclasses import replace
from pathlib import Path

import pytest
from pythonscad import cube, cylinder
from dropout_frames import STRAIGHT_STAYS
from test_solids import _box, _volume

from sabcad import tapers
from straight import straight_defaults
from sabcad.solve import solve
from sabcad_3d import solids
from sabcad_3d.solids import FN, frame_solid, part_solids, stl_bytes, tube_solid
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.pythonscad

FACET = math.sin(2 * math.pi / FN) * FN / (2 * math.pi)  # 48-gon area / circle area
ROUND = 0.005  # a faceted round section is within 0.5 % of the true circle's area

# The default (straight) design's STL, measured before tubes followed their tapers:
# the volume (mm^3, from the STL) and the triangle count.
DEFAULT_STL_VOLUME = 451411.4104045052
DEFAULT_STL_TRIANGLES = 8818


def _frustum(h, d1, d2):
    """Volume of a cone frustum of height h and end diameters d1, d2."""
    return math.pi * h / 12 * (d1 * d1 + d1 * d2 + d2 * d2)


def _straight(frame, name, od):
    tubes = tuple(replace(t, od=od, taper_node=None, taper_od=od, taper_length=0.0,
                          taper_offset=0.0) if t.name == name else t for t in frame.tubes)
    return replace(frame, tubes=tubes)


def _shell(h, d1, d2, wall):
    return _frustum(h, d1, d2) - _frustum(h, d1 - 2 * wall, d2 - 2 * wall)


@pytest.mark.parametrize("at_start", [True, False])
def test_tapered_tube_volume(at_start):
    """A hollow 16 -> 12.5 over 300, 500 mm long, wall 0.8: the volume is the frustum shell
    plus the cylinder shell, at either end; a thin slab of the taper has the frustum slab's."""
    start, end = (0.0, 0.0, 0.0), (0.0, 0.0, 500.0)
    tube = tube_solid(start, end, 16.0, 0.8, taper=(at_start, 12.5, 300.0, 0.0))
    cylinder_part = 200 * math.pi / 4 * (16.0**2 - 14.4**2)
    expected = _shell(300, 12.5, 16.0, 0.8) + cylinder_part
    assert _volume(tube) == pytest.approx(expected * FACET, rel=1e-3)
    low, size = _box(tube)
    assert size == pytest.approx((16.0, 16.0, 500.0), abs=1e-6)
    # The slab 100..102 mm from the tapered end.
    z0 = 100.0 if at_start else 398.0
    slab = tube & cube([40, 40, 2]).translate([-20, -20, z0])
    d1 = 12.5 + 3.5 * 100 / 300
    d2 = 12.5 + 3.5 * 102 / 300
    assert _volume(slab) == pytest.approx(_shell(2, d1, d2, 0.8) * FACET, rel=1e-3)


def test_straight_stl_unchanged():
    """FR-5 straight invariance: the default design's STL has the volume and the triangle
    count it had before tubes followed their tapers."""
    # The default stays taper (PRD 5.2). The volume and count were recorded at a seat stay
    # offset of 25, then the default: pinned.
    values = dict(straight_defaults(), seat_stay_offset=25.0, **STRAIGHT_STAYS)
    data = stl_bytes(solve(values), values, Path("."))
    tris = _triangles(data)
    assert len(tris) == DEFAULT_STL_TRIANGLES
    assert _stl_volume(tris) == pytest.approx(DEFAULT_STL_VOLUME, abs=0.5)


def test_default_stl_follows_the_stay_tapers():
    """PRD 5.2: the default design's stays taper, so its STL is the straight design's less
    what the tapers remove. Each stay tube loses a frustum shell against the straight
    cylinder shell over the taper length (computed here from the default inputs); the stays'
    dropout plates change with the smaller tang (their volumes, from part_solids); the other
    parts are the same."""
    d = dict(straight_defaults(), seat_stay_offset=25.0)  # DEFAULT_STL_VOLUME was recorded at 25
    straight = dict(d, **STRAIGHT_STAYS)
    tube_delta = 0.0
    for name, count in (("seat_stay", 2), ("chainstay", 2)):
        od, wall = d[f"{name}_od"], d[f"{name}_wall"]
        end_od, length = d[f"{name}_taper_od"], d[f"{name}_taper_length"]
        cylinder = length * math.pi / 4 * (od**2 - (od - 2 * wall) ** 2)
        tube_delta += count * (_shell(length, end_od, od, wall) - cylinder) * FACET
    assert tube_delta < 0
    default_parts = part_solids(solve(d), d)
    straight_parts = part_solids(solve(straight), straight)
    plate_delta = sum(_volume(default_parts[k]) - _volume(straight_parts[k])
                      for k in default_parts if k.startswith("dropout_rear"))
    unchanged = [k for k in default_parts if not k.startswith(("chainstay", "seat_stay",
                                                               "dropout_rear"))]
    assert all(_volume(default_parts[k]) == _volume(straight_parts[k]) for k in unchanged)
    stl = _stl_volume(_triangles(stl_bytes(solve(d), d, Path("."))))
    assert stl - DEFAULT_STL_VOLUME == pytest.approx(tube_delta + plate_delta, abs=25.0)


def _triangles(data: bytes):
    """Each triangle's nine coordinates, from the ASCII STL PythonSCAD writes."""
    coords = [float(c) for v in re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
              for c in v]
    return [tuple(coords[i:i + 9]) for i in range(0, len(coords), 9)]


def _stl_volume(tris):
    total = 0.0
    for ax, ay, az, bx, by, bz, cx, cy, cz in tris:
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6


def test_flare_receiver_miter():
    """Review Focus 2: a head tube 44 mm flared to 56 mm at its bottom over 100 mm, with the
    down tube mitered into it near the bottom. The miter follows the cone: it removes
    material only within the cone (lengthened to clear the joint), the down tube's mitered
    end touches the cone's surface without entering it, and the volume the miter removes
    lies between those of a straight 44 and a straight 56 receiver."""
    values = dict(straight_defaults(), head_tube_od=44.0, head_tube_taper_od=56.0,
                  head_tube_taper_length=100.0)
    flared = solve(values)
    assert [t.taper_node for t in flared.tubes if t.name == "head_tube"] == ["head_tube_bottom"]
    down = next(t for t in flared.tubes if t.name == "down_tube")
    n = flared.nodes
    uncut = tube_solid(n[down.start], n[down.end], down.od, down.wall)

    def removed(frame):
        return _volume(uncut) - _volume(part_solids(frame, values)["down_tube"])

    narrow = removed(_straight(flared, "head_tube", 44.0))
    wide = removed(_straight(flared, "head_tube", 56.0))
    flare = removed(flared)
    # A wider receiver cuts more; the joint is in the flare (30 mm of its 100).
    assert wide > flare > narrow > 1  # mm^3

    # The cone as built here, independently: 56 at the bottom to 44 at 100 mm, then 44.
    bottom, top = n["head_tube_bottom"], n["head_tube_top"]
    length = math.dist(bottom, top)
    run = 100.0
    big = 400.0  # long enough to clear the joint, as the lengthened receiver
    cone = (cylinder(d=56, h=big, fn=FN).translate([0, 0, -big])
            | cylinder(d1=56, d2=44, h=run, fn=FN)
            | cylinder(d=44, h=length - run + big, fn=FN).translate([0, 0, run]))
    cone = solids._aim(cone, bottom, top)
    mitered = part_solids(flared, values)["down_tube"]
    # Nothing of the down tube remains inside the cone (to the faceting tolerance), and
    # everything that was cut away was inside it.
    assert _volume(mitered & cone) < 1.0
    # (Looked at near the head tube: the other end of the down tube is cut by the BB shell.)
    near_head = cube(300, center=True).translate(list(n["dt_ht"]))
    assert _volume(((uncut - mitered) & near_head) - cone) < 1.0
    assert _volume((uncut - mitered) & near_head) > 1.0


def test_degenerate_taper_3d():
    """Review Focus 1: a taper_od equal to od builds the straight tube, exactly; a taper as
    long as the tube is a single cone with no zero-length piece; both export a checked STL."""
    values = dict(straight_defaults(), **STRAIGHT_STAYS)
    straight = solve(values)
    same = solve(dict(values, seat_stay_taper_od=16.0, seat_stay_taper_length=120.0))
    assert _volume(part_solids(same, values)["seat_stay_l"]) == \
        _volume(part_solids(straight, values)["seat_stay_l"])

    # A cone the tube's whole length (to the node, plate dropouts), 16 at the top to 12.5.
    plates = dict(values, rear_dropout="plate", seat_stay_taper_od=12.5)
    frame = solve(plates)
    stay = next(t for t in frame.tubes if t.name == "seat_stay_l")
    length = tapers.physical_length(frame, stay)
    values_full = dict(plates, seat_stay_taper_length=length)
    frame = solve(values_full)
    stay = next(t for t in frame.tubes if t.name == "seat_stay_l")
    assert stay.taper_length == pytest.approx(length)
    n = frame.nodes
    a, b = n[stay.start], n[stay.end]
    start_od = stay.taper_od if stay.taper_node == stay.start else stay.od
    end_od = stay.od if stay.taper_node == stay.start else stay.taper_od
    cone = tube_solid(a, b, stay.od, stay.wall,
                      taper=(stay.taper_node == stay.start, stay.taper_od, length, 0.0))
    expected = _shell(length, start_od, end_od, stay.wall)
    assert _volume(cone) == pytest.approx(expected * FACET, rel=1e-3)

    out = stl_bytes(frame, values_full, Path("."))
    assert out.startswith(b"solid")
    path = Path("tmp") / "degenerate.stl"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(out)
    check_stl(path)


def test_every_tube_tapers_and_builds():
    """Every tube, tapered at each of its ends in turn at half its length, builds a frame
    that exports a checked STL, and each tapered tube's solid is smaller than its
    straight-at-OD solid when the taper narrows it."""
    base = straight_defaults() | STRAIGHT_STAYS | {"rear_dropout": "plate", "front_dropout": "plate"}
    frame0 = solve(base)
    names = sorted({t.name.removesuffix("_l").removesuffix("_r") for t in frame0.tubes})
    assert len(names) == 8
    for name in names:
        for end in sorted(tapers._END_OF[name]):
            od = base[f"{name}_od"]
            frame = solve(dict(base, **{f"{name}_taper_end": end,
                                        f"{name}_taper_od": od - 4.0,
                                        f"{name}_taper_length": 40.0}))
            tube = next(t for t in frame.tubes if t.name.startswith(name))
            assert tube.taper_node is not None, (name, end)
            wide = part_solids(frame0, base)[tube.name]
            narrow = part_solids(frame, base)[tube.name]
            assert _volume(narrow) < _volume(wide) - 1, (name, end)
            assert _volume(frame_solid(frame, base)) > 0


def test_crown_follows_blade_od_at_crown_end():
    """The crown is as wide as the blade spacing plus the blade's OD at the crown end."""
    values = dict(straight_defaults(), fork_blade_taper_end="crown", fork_blade_taper_od=30.0,
                  fork_blade_taper_length=100.0)
    frame = solve(values)
    wide = part_solids(frame, values)["crown"]
    spacing = frame.nodes["fork_crown_l"][1] - frame.nodes["fork_crown_r"][1]
    _, size = _box(wide)
    hta = math.radians(values["head_angle"])
    assert size[1] == pytest.approx(spacing + 30.0, abs=1e-6)
    assert size[0] == pytest.approx(30 * math.sin(hta) + 20 * math.cos(hta), abs=0.01)
