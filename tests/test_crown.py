# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown (PRD 6.3, FR-10, FR-18) and the refusal of blades that overlap the
steerer at it (FR-5).

The crown is CROWN_HEIGHT 20 mm along the steering axis with its top face at the crown race;
in plan a stadium, the blade spacing long, with semicircular ends of radius blade OD/2 + 4
centered on the blades; the steerer's OD bored through it; each blade in a socket of its OD at
the crown end, 15 mm deep from the crown's bottom face, along the blade's end leg. The blade
ends at the socket floor. The Side view draws the crown's outline, a rectangle 20 mm tall
along the steering axis and blade OD + 8 deep.
"""

import hashlib
import math

import pytest
from straight import straight_defaults
from test_solids import _volume

from sabcad.curves import path_of
from sabcad.drawing.primitives import Marked, Polyline
from sabcad.drawing.side import side_view
from sabcad.params import defaults
from sabcad.solve import solve
from sabcad.validate import check
from sabcad_3d.solids import FN, part_solids

HEIGHT, DEPTH, WALL = 20.0, 15.0, 4.0
# The area of a FN-gon as a fraction of its circle's.
FACET = math.sin(2 * math.pi / FN) * FN / (2 * math.pi)
OVERLAP = "Fork blades overlap the steerer at the crown"

CASES = {
    "defaults": defaults(),
    "straight": straight_defaults(),
    "wide spacing, fat blades": dict(straight_defaults(), fork_blade_spacing_crown=90.0,
                                     fork_blade_od=30.0, fork_blade_taper_od=30.0),
    "blade tapered at the crown": dict(straight_defaults(), fork_blade_taper_end="crown",
                                       fork_blade_taper_od=22.0, fork_blade_taper_length=120.0),
    "steerer tapered at the crown": dict(straight_defaults(), steerer_taper_end="crown",
                                         steerer_taper_od=22.0, steerer_taper_length=80.0),
}


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v)


def _sub(a, b):
    return tuple(p - q for p, q in zip(a, b))


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b))


def _built(values):
    frame, problems = check(values)
    assert problems == []
    return frame, part_solids(frame, values)


def _up(frame):
    n = frame.nodes
    return _unit(_sub(n["head_tube_top"], n["head_tube_bottom"]))


def _ends(frame, name):
    """(OD at its crown end, unit direction down its end leg at the crown) of the blade."""
    n = frame.nodes
    blade = next(t for t in frame.tubes if t.name == name)
    od = blade.taper_od if blade.taper_node == blade.start else blade.od
    if blade.bends:
        return od, tuple(-c for c in path_of(n, blade).end_tangent)
    return od, _unit(_sub(n[blade.end], n[blade.start]))


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
def test_crown_volume(case):
    """FR-10: the crown's volume is the stadium's area times 20, less the steerer's bore through
    it and the two sockets, each 15 mm between the planes of the floor and the bottom face. A
    socket tilted from the steering axis by a angle holds its section's area times 15 / cos
    (a prism between two parallel planes), 20 and 15 being the inputs of the design, not the
    model's. A faceted round's area is FACET of its circle's."""
    values = CASES[case]
    frame, parts = _built(values)
    up = _up(frame)
    blade_od, leg = _ends(frame, "fork_blade_l")
    steerer = next(t for t in frame.tubes if t.name == "steerer")
    steerer_od = steerer.taper_od if steerer.taper_node == steerer.start else steerer.od
    spacing = values["fork_blade_spacing_crown"]
    radius = blade_od / 2 + WALL
    stadium = 2 * radius * spacing + FACET * math.pi * radius**2
    bore = FACET * math.pi * (steerer_od / 2) ** 2 * HEIGHT
    socket = FACET * math.pi * (blade_od / 2) ** 2 * DEPTH / -_dot(leg, up)
    want = stadium * HEIGHT - bore - 2 * socket
    assert _volume(parts["crown"]) == pytest.approx(want, rel=2e-4)


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
def test_crown_extent(case):
    """FR-10: the top face lies at the crown race and the bottom face 20 mm down the steering
    axis; across the frame it spans the blade spacing plus the blade's crown-end OD plus the
    two walls of 4 mm."""
    values = CASES[case]
    frame, parts = _built(values)
    up, race = _up(frame), frame.nodes["crown_race"]
    vertices, _ = parts["crown"].mesh()
    heights = [_dot(_sub(v, race), up) for v in vertices]
    assert max(heights) == pytest.approx(0.0, abs=1e-6)
    assert min(heights) == pytest.approx(-HEIGHT, abs=1e-6)
    blade_od, _ = _ends(frame, "fork_blade_l")
    across = max(v[1] for v in vertices) - min(v[1] for v in vertices)
    assert across == pytest.approx(values["fork_blade_spacing_crown"] + blade_od + 2 * WALL,
                                   abs=1e-6)


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("name", ["fork_blade_l", "fork_blade_r"])
def test_blade_ends_on_its_socket_floor(case, name):
    """FR-10: the blade's top end lies in the plane of its socket floor, 15 mm above the crown's
    bottom face along the steering axis (5 mm under the crown race): no vertex of the blade is
    above that plane, and its ring of vertices is on it."""
    values = CASES[case]
    frame, parts = _built(values)
    up, race = _up(frame), frame.nodes["crown_race"]
    bottom = tuple(r - HEIGHT * u for r, u in zip(race, up))
    vertices, _ = parts[name].mesh()
    heights = [_dot(_sub(v, bottom), up) for v in vertices]
    assert max(heights) == pytest.approx(DEPTH, abs=1e-6)
    assert sum(1 for h in heights if abs(h - DEPTH) < 1e-6) >= FN


@pytest.mark.pythonscad
def test_crown_material_by_probe():
    """FR-10: probes on the straight defaults. On the steering axis, 10 mm below the top face,
    the steerer's bore is empty and so is the socket on a blade's axis 12 mm below it; the same
    blade axis 2 mm below the top face (above the socket floor, 5 mm down) and a point midway
    between the bore and the socket are material."""
    values = straight_defaults()
    frame, parts = _built(values)
    up, race = _up(frame), frame.nodes["crown_race"]
    crown = parts["crown"]

    def along(point, depth):
        return list(p - depth * u for p, u in zip(point, up))

    assert not crown.inside(along(race, 10))
    blade = frame.nodes["fork_crown_l"]
    _, leg = _ends(frame, "fork_blade_l")
    below_floor = [b + (12 / -_dot(leg, up)) * c for b, c in zip(blade, leg)]
    assert not crown.inside(below_floor)
    above_floor = [b + (2 / -_dot(leg, up)) * c for b, c in zip(blade, leg)]
    assert crown.inside(above_floor)
    between = along(tuple((r + b) / 2 for r, b in zip(race, blade)), 10)
    assert crown.inside(between)


# --- The Side view ---------------------------------------------------------------------------


def _crown_outline(view):
    [group] = [i for i in view.items if isinstance(i, Marked) and i.tag == "OutlineCrown"]
    [outline] = group.items
    assert isinstance(outline, Polyline) and outline.style == "outline" and outline.closed
    return outline.points


def test_side_outline_corners_by_hand():
    """FR-18: at the defaults the Side view's crown is a rectangle, 20 mm along the steering
    axis down from the crown race and 25.4 + 8 = 33.4 mm across it, centered on the axis. The
    axis rises at the head angle 73 degrees to the rear: up = (-cos, sin), forward across it
    (sin, cos); from the crown race at the frame's own numbers."""
    values = defaults()
    frame, problems = check(values)
    assert problems == []
    rx, _, rz = frame.nodes["crown_race"]
    hta = math.radians(values["head_angle"])
    up, fwd = (-math.cos(hta), math.sin(hta)), (math.sin(hta), math.cos(hta))
    half, low = 33.4 / 2, 20.0
    want = [(rx - half * fwd[0], rz - half * fwd[1]), (rx + half * fwd[0], rz + half * fwd[1]),
            (rx + half * fwd[0] - low * up[0], rz + half * fwd[1] - low * up[1]),
            (rx - half * fwd[0] - low * up[0], rz - half * fwd[1] - low * up[1])]
    got = _crown_outline(side_view(frame, bb_shell_od=values["bb_shell_od"]))
    assert len(got) == 4
    assert [c for p in sorted(got) for c in p] == pytest.approx(
        [c for p in sorted(want) for c in p], abs=1e-9)


def test_side_outline_follows_the_blade_od_at_the_crown():
    """FR-18: the outline is the blade's OD at its crown end plus 8 mm deep, a tapered blade's
    taper OD there."""
    values = dict(straight_defaults(), fork_blade_taper_end="crown", fork_blade_taper_od=22.0,
                  fork_blade_taper_length=120.0)
    frame, problems = check(values)
    assert problems == []
    a, b, c, d = _crown_outline(side_view(frame))
    assert math.dist(a, b) == pytest.approx(22.0 + 8.0, abs=1e-9)
    assert math.dist(b, c) == pytest.approx(20.0, abs=1e-9)


# --- The refusal (FR-5) ----------------------------------------------------------------------


def _problems(**changes):
    _, problems = check(dict(defaults(), **changes))
    return [p for p in problems if p.message.startswith(OVERLAP)]


def test_the_defaults_are_not_refused():
    """The defaults' 70 mm clears 25.4 + 28.6 + 2 = 56 mm."""
    assert _problems() == []


def test_refused_just_under_the_edge():
    """FR-5: blades whose centers are less than blade OD + steerer OD + 2 mm apart (25.4 + 28.6
    + 2 = 56 mm) are refused, naming the numbers and the inputs that set them; 56 mm is not."""
    assert _problems(fork_blade_spacing_crown=56.0) == []
    [problem] = _problems(fork_blade_spacing_crown=55.99)
    assert problem.message == (
        "Fork blades overlap the steerer at the crown: their centers are 55.99 mm apart, less "
        "than the blade OD at the crown (25.4 mm) plus the steerer OD at the crown (28.6 mm) "
        "plus 2 mm, 56 mm (fork_blade_spacing_crown, fork_blade_od, steerer_od).")
    assert problem.params == ("fork_blade_spacing_crown", "fork_blade_od", "steerer_od")
    assert _problems(fork_blade_spacing_crown=30.0) != []


@pytest.mark.parametrize("changes, edge", [
    ({"fork_blade_od": 30.0, "fork_blade_taper_od": 30.0}, 60.6),
    ({"steerer_od": 32.0}, 59.4),
    ({"steerer_taper_end": "crown", "steerer_taper_od": 20.0, "steerer_taper_length": 80.0},
     47.4),
    ({"fork_blade_taper_end": "crown", "fork_blade_taper_od": 20.0,
      "fork_blade_taper_length": 120.0}, 50.6),
    # A taper at the other end leaves the crown end's OD alone.
    ({"steerer_taper_end": "top", "steerer_taper_od": 20.0, "steerer_taper_length": 80.0}, 56.0),
])
def test_the_edge_follows_the_ods_at_the_crown(changes, edge):
    """FR-5: both ODs are taken with the tapers applied, at the crown end: the edge moves with
    them, 0.01 mm under it is refused and the edge itself is not."""
    assert _problems(fork_blade_spacing_crown=edge, **changes) == []
    assert _problems(fork_blade_spacing_crown=round(edge - 0.01, 2), **changes) != []


def test_a_refusal_gives_no_frame():
    """FR-5, FR-16: a refused design has no frame, so no drawing and no STL is made from it."""
    frame, problems = check(dict(defaults(), fork_blade_spacing_crown=40.0))
    assert frame is None and problems


def test_solve_is_not_what_refuses():
    """The design is solvable: only the post-solve check refuses it, so the numbers come from
    the same solve as for any design."""
    values = dict(defaults(), fork_blade_spacing_crown=40.0)
    assert solve(values).nodes["fork_crown_l"][1] == pytest.approx(20.0)


# --- Nothing else in the STL changed (FR-10, FR-12) ------------------------------------------


def _digest(solid) -> str:
    """The solid's mesh as a set of triangles (vertices to 5 decimals, each triangle from its
    least vertex, all sorted): the same shape gives the same digest in any order."""
    vertices, faces = solid.mesh()
    triangles = []
    for face in faces:
        for i in range(1, len(face) - 1):
            t = [tuple(round(vertices[k][c], 5) + 0.0 for c in range(3))
                 for k in (face[0], face[i], face[i + 1])]
            j = t.index(min(t))
            triangles.append(tuple(t[j:] + t[:j]))
    return hashlib.sha256(repr(sorted(triangles)).encode()).hexdigest()[:16]


# `_digest` of every part but the crown and the blades, taken with the code before the flat
# crown (ccfb4f8): the crown changes those three parts and no other.
BEFORE_THE_FLAT_CROWN = {
    "defaults": {
        "bb_shell": "2442dfd1dfc52fd0", "chainstay_l": "a1d33e4f59a3a19b",
        "chainstay_r": "073af7e7fac15c22", "down_tube": "e1ae070d95b85cf8",
        "dropout_front_l": "b6c7b7768e8e1fd4", "dropout_front_r": "21541e089f140966",
        "dropout_rear_l": "0bfc2e0e3078c5a2", "dropout_rear_r": "103e94cf7ddbe3eb",
        "head_tube": "54296d1d8e55cfee", "seat_stay_l": "1a581a8651c8365c",
        "seat_stay_r": "b50dec6666493814", "seat_tube": "d60f976b93b0c98a",
        "steerer": "f0b99253d5523d71", "top_tube": "11985fea1fb3c836"},
    "straight": {
        "bb_shell": "2442dfd1dfc52fd0", "chainstay_l": "ae09a06be08cef59",
        "chainstay_r": "ecf966d5db9421fd", "down_tube": "e1ae070d95b85cf8",
        "dropout_front_l": "6540477c187eaf41", "dropout_front_r": "8f6c1648d6d9730e",
        "dropout_rear_l": "6b1c487e34111eeb", "dropout_rear_r": "53323ba05860be37",
        "head_tube": "54296d1d8e55cfee", "seat_stay_l": "92fb484d3f82e367",
        "seat_stay_r": "25131eeb7defc4b9", "seat_tube": "d60f976b93b0c98a",
        "steerer": "f0b99253d5523d71", "top_tube": "11985fea1fb3c836"},
}


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", BEFORE_THE_FLAT_CROWN)
def test_only_the_crown_and_the_blades_changed(case):
    """FR-10, FR-12: every part but the crown and the two fork blades is, facet for facet, what
    it was before the flat crown."""
    _, parts = _built(CASES[case])
    assert {k: _digest(s) for k, s in parts.items() if k not in
            ("crown", "fork_blade_l", "fork_blade_r")} == BEFORE_THE_FLAT_CROWN[case]
