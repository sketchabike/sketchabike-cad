# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown (PRD 6.3, FR-10, FR-18) and the refusal of blades that overlap the
steerer at it (FR-5).

The crown is CROWN_HEIGHT 20 mm along the steering axis with its top face at the crown race;
in plan a stadium, the blade spacing long, with semicircular ends of radius blade OD/2 + 4
centered on the blades, joined by a round boss of radius steerer OD/2 + 4 about the steering
axis; the steerer's OD bored through it; each blade in a socket as wide as the blade's largest
OD inside it, 15 mm deep from the crown's bottom face, along the blade's end leg. The blade
ends at the socket floor. The Side view draws the crown's outline, a rectangle 20 mm tall
along the steering axis and the wider of the blade's and steerer's ODs + 8 deep.
"""

import hashlib
import math
from dataclasses import replace

import pytest
from straight import straight_defaults
from test_solids import _volume

from sabcad.crown import crown_ods, socket_width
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
    # A steerer wider than the stadium is deep (blade OD + 8): the boss keeps 4 mm of wall.
    "steerer tapered to 38.1": dict(straight_defaults(), steerer_taper_end="crown",
                                    steerer_taper_od=38.1, steerer_taper_length=150.0),
    "steerer tapered to 38.1, blades 28.6 at 80": dict(
        straight_defaults(), steerer_taper_end="crown", steerer_taper_od=38.1,
        steerer_taper_length=150.0, fork_blade_od=28.6, fork_blade_taper_od=28.6,
        fork_blade_spacing_crown=80.0),
    "steerer straight at 38.1": dict(straight_defaults(), steerer_od=38.1, steerer_taper_od=38.1),
    # W, not the blade's OD at the crown end, sets the sockets and the walls.
    "steep crown taper 10 over 20": dict(straight_defaults(), fork_blade_taper_end="crown",
                                         fork_blade_taper_od=10.0, fork_blade_taper_length=20.0),
    "blade larger toward the crown": dict(straight_defaults(), fork_blade_taper_end="crown",
                                          fork_blade_taper_od=32.0,
                                          fork_blade_taper_length=100.0),
    "blade 35 to 25 at the crown": dict(straight_defaults(), fork_blade_od=35.0,
                                        fork_blade_taper_end="crown", fork_blade_taper_od=25.0,
                                        fork_blade_taper_length=20.0,
                                        fork_blade_spacing_crown=80.0),
}


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v)


def _sub(a, b):
    return tuple(p - q for p, q in zip(a, b))


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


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


def _steerer_od(frame):
    steerer = next(t for t in frame.tubes if t.name == "steerer")
    return steerer.taper_od if steerer.taper_node == steerer.start else steerer.od


def _blade_od_down(values, depth):
    """The blade's OD `depth` mm along it from the crown, from the inputs: linear from the taper
    OD to the OD over the taper length when it tapers at the crown, else its OD (a taper at the
    dropout end is far from the crown)."""
    if values["fork_blade_taper_end"] != "crown" or values["fork_blade_taper_length"] <= 0:
        return values["fork_blade_od"]
    t = min(depth / values["fork_blade_taper_length"], 1.0)
    return values["fork_blade_taper_od"] + (values["fork_blade_od"]
                                            - values["fork_blade_taper_od"]) * t


def _socket_od(values, leg, up):
    """W by hand: the larger of the blade's ODs at the socket floor (5 mm under the race along the
    steering axis) and at the bottom face (20 mm), each 1 / cos of the leg's tilt along the leg.
    Above the floor the crown is solid, so the OD at the race does not count."""
    cosine = -_dot(leg, up)
    return max(_blade_od_down(values, (HEIGHT - DEPTH) / cosine),
               _blade_od_down(values, HEIGHT / cosine))


def _polygon(r, center, n=FN):
    """The FN-gon of a faceted cylinder of radius r, first vertex on +x."""
    return [(center[0] + r * math.cos(2 * math.pi * k / n),
             center[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _span(polygon, x):
    """The y interval of a convex polygon at x, or None."""
    ys = []
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        if min(x0, x1) <= x <= max(x0, x1):
            if x1 == x0:
                ys += [y0, y1]
            else:
                ys.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return (min(ys), max(ys)) if ys else None


def _plan_area(polygons, steps=20000):
    """The area of a union of convex polygons: a midpoint sweep in x summing the union of their
    y intervals at each x. The outlines are straight, so the sum is exact between the kinks of
    the union's outline; each kink adds an error of order step^2 (step about 0.005 mm), under
    1e-6 of the area."""
    lo = min(x for p in polygons for x, _ in p)
    hi = max(x for p in polygons for x, _ in p)
    step = (hi - lo) / steps
    total = 0.0
    for i in range(steps):
        x = lo + (i + 0.5) * step
        covered, end = 0.0, -math.inf
        for a, b in sorted(s for s in (_span(p, x) for p in polygons) if s):
            a = max(a, end)
            if b > a:
                covered += b - a
            end = max(end, b)
        total += covered * step
    return total


def _crown_plan(spacing, socket, steerer_od):
    """The crown's plan, by hand: the two FN-gons of the blade ends, radius W/2 + 4, at
    +-spacing/2, the bar between them, and the boss, an FN-gon of radius steerer OD/2 + 4."""
    r = socket / 2 + WALL
    bar = [(-r, -spacing / 2), (r, -spacing / 2), (r, spacing / 2), (-r, spacing / 2)]
    return [_polygon(r, (0, -spacing / 2)), _polygon(r, (0, spacing / 2)), bar,
            _polygon(steerer_od / 2 + WALL, (0, 0))]


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
def test_crown_volume(case):
    """FR-10: the crown's volume is its plan's area times 20, less the steerer's bore through it
    and the two sockets, each 15 mm between the planes of the floor and the bottom face. The
    plan is the stadium of the blade ends plus the steerer's boss (`_plan_area`, a sweep of the
    faceted outlines, error under 1e-6 of the area). A socket tilted from the steering axis holds
    its section's area times 15 / cos of the tilt (a prism between two parallel planes), its
    width the blade's largest OD inside it. A faceted round's area is FACET of its circle's."""
    values = CASES[case]
    frame, parts = _built(values)
    up = _up(frame)
    _, leg = _ends(frame, "fork_blade_l")
    steerer_od = _steerer_od(frame)
    wide = _socket_od(values, leg, up)
    plan = _plan_area(_crown_plan(values["fork_blade_spacing_crown"], wide, steerer_od))
    bore = FACET * math.pi * (steerer_od / 2) ** 2 * HEIGHT
    socket = FACET * math.pi * (wide / 2) ** 2 * DEPTH / -_dot(leg, up)
    want = plan * HEIGHT - bore - 2 * socket
    assert _volume(parts["crown"]) == pytest.approx(want, rel=2e-4)


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
def test_crown_extent(case):
    """FR-10: the top face lies at the crown race and the bottom face 20 mm down the steering
    axis; across the frame it spans the wider of the stadium (the blade spacing plus W plus two
    walls of 4 mm) and the boss (the steerer's crown-end OD plus two walls)."""
    values = CASES[case]
    frame, parts = _built(values)
    up, race = _up(frame), frame.nodes["crown_race"]
    vertices, _ = parts["crown"].mesh()
    heights = [_dot(_sub(v, race), up) for v in vertices]
    assert max(heights) == pytest.approx(0.0, abs=1e-6)
    assert min(heights) == pytest.approx(-HEIGHT, abs=1e-6)
    _, leg = _ends(frame, "fork_blade_l")
    across = max(v[1] for v in vertices) - min(v[1] for v in vertices)
    wide = _socket_od(values, leg, up)
    assert across == pytest.approx(max(values["fork_blade_spacing_crown"] + wide + 2 * WALL,
                                       _steerer_od(frame) + 2 * WALL), abs=1e-6)


def _components(solid) -> int:
    """The number of connected shells of the solid's mesh (faces joined by shared vertices)."""
    _, faces = solid.mesh()
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for face in faces:
        for a in face[1:]:
            parent[find(a)] = find(face[0])
        find(face[0])
    return len({find(a) for a in parent})


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", CASES)
def test_crown_is_one_solid_with_a_wall_round_the_bore(case):
    """FR-10: the crown is ONE connected shell, and there is material all the way round the
    steerer's bore: 24 probes 2 mm from the bore (inside the 4 mm of wall), 10 mm below the top
    face, are all solid. With a steerer wider than the stadium is deep that holds only because
    of the boss."""
    values = CASES[case]
    frame, parts = _built(values)
    up, race = _up(frame), frame.nodes["crown_race"]
    crown = parts["crown"]
    assert _components(crown) == 1
    across = (0.0, 1.0, 0.0)
    fore = _unit(_cross(across, up))
    ring = _steerer_od(frame) / 2 + 2.0
    center = [r - 10 * u for r, u in zip(race, up)]
    for k in range(24):
        a = 2 * math.pi * k / 24
        probe = [c + ring * (math.cos(a) * f + math.sin(a) * y)
                 for c, f, y in zip(center, fore, across)]
        assert crown.inside(probe), (case, k)


@pytest.mark.pythonscad
@pytest.mark.parametrize("case", ["defaults", "blade tapered at the crown",
                                  "wide spacing, fat blades", "steep crown taper 10 over 20",
                                  "blade larger toward the crown"])
@pytest.mark.parametrize("name", ["fork_blade_l", "fork_blade_r"])
def test_sockets_fit_their_blades(case, name):
    """FR-10: a socket is as wide as the blade's largest OD inside it. A blade that tapers
    smaller at the crown is wider where it leaves the crown than at its end. On both sides, at 6
    angles and 3 depths between the floor and the bottom face, a point 0.05 mm inside the blade's
    own surface at that depth is in the blade and not in the crown (the socket is empty around
    the blade), and a point 0.3 mm outside the socket is in the crown."""
    values = CASES[case]
    frame, parts = _built(values)
    up = _up(frame)
    _, leg = _ends(frame, name)
    node = frame.nodes["fork_crown_l" if name.endswith("_l") else "fork_crown_r"]
    side = _unit(_cross(leg, up))
    other = _cross(leg, side)
    wide = _socket_od(values, leg, up)
    if case == "blade tapered at the crown":
        assert wide > _blade_od_down(values, 0.0) + 0.3
    for height in (-8.0, -12.0, -18.0):  # below the race (the probe ring tilts +-1.5 mm with the leg)
        along = height / _dot(leg, up)
        center = [n + along * c for n, c in zip(node, leg)]
        blade_r = _blade_od_down(values, along) / 2
        for k in range(6):
            a = 2 * math.pi * k / 6
            direction = [math.cos(a) * s + math.sin(a) * o for s, o in zip(side, other)]
            on_blade = [c + (blade_r - 0.05) * d for c, d in zip(center, direction)]
            assert parts[name].inside(on_blade), (case, name, height, k)
            assert not parts["crown"].inside(on_blade), (case, name, height, k)
            outside = [c + (wide / 2 + 0.3) * d for c, d in zip(center, direction)]
            assert parts["crown"].inside(outside), (case, name, height, k)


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


@pytest.mark.parametrize("changes, want", [
    # Tapered larger toward the crown: 32 at the race, linear to 25.4 over 100 mm along the blade;
    # W is the OD at the floor (5 / cos down), not 32 and not the smaller OD at the bottom face.
    (dict(fork_blade_taper_end="crown", fork_blade_taper_od=32.0, fork_blade_taper_length=100.0),
     "floor"),
    # Tapered smaller: 22 at the race growing over 60 mm: W is the OD at the bottom face.
    (dict(fork_blade_taper_end="crown", fork_blade_taper_od=22.0, fork_blade_taper_length=60.0),
     "bottom"),
    ({}, "plain"),
])
def test_socket_width_by_hand(changes, want):
    """FR-10: W is the larger of the blade's ODs at the socket floor and at the bottom face, each
    measured along the end leg; no taper: the blade's OD."""
    values = dict(straight_defaults(), **changes)
    frame, _ = _built(values)
    _, leg = _ends(frame, "fork_blade_l")
    cosine = -_dot(leg, _up(frame))
    floor, bottom = (_blade_od_down(values, d / cosine) for d in (HEIGHT - DEPTH, HEIGHT))
    expected = {"floor": floor, "bottom": bottom, "plain": 25.4}[want]
    assert max(floor, bottom) == pytest.approx(expected)
    if want == "floor":
        assert floor > bottom and floor < 32.0 - 0.1  # not the OD at the race
    if want == "bottom":
        assert bottom > floor and bottom > 22.0 + 0.1
    assert crown_ods(frame)[1] == pytest.approx(expected, abs=1e-9)



@pytest.mark.parametrize("lift", [0.0, 50.0], ids=["perpendicular", "points up"])
def test_socket_width_raises_on_a_leg_that_does_not_point_down(lift):
    """No input range reaches a blade whose end leg is not heading down the steering axis (cosine
    0 or below); it is an internal error, not a divide by zero and not a value."""
    frame, _ = _built(straight_defaults())
    blade = next(t for t in frame.tubes if t.name == "fork_blade_l")
    up, start = _up(frame), frame.nodes[blade.start]
    leg = tuple(c * 100.0 for c in _unit(_sub(frame.nodes[blade.end], start)))
    along_up = _dot(leg, up)
    # Remove the leg's component along the axis, then add `lift` back along it.
    end = tuple(s + c - along_up * u + lift * u for s, c, u in zip(start, leg, up))
    bent = replace(frame, nodes=dict(frame.nodes, **{blade.end: end}))
    with pytest.raises(ValueError, match="end leg does not run down the steering axis"):
        socket_width(bent)


def test_socket_width_raises_on_a_leg_with_a_nan_cosine():
    """A leg whose cosine is NaN is refused like one that does not point down; NaN must not pass
    the guard and come back as a width."""
    frame, _ = _built(straight_defaults())
    blade = next(t for t in frame.tubes if t.name == "fork_blade_l")
    nan = float("nan")
    bent = replace(frame, nodes=dict(frame.nodes, **{blade.end: (nan, nan, nan)}))
    with pytest.raises(ValueError, match="end leg does not run down the steering axis"):
        socket_width(bent)


# --- The Side view ---------------------------------------------------------------------------


def _crown_outline(view):
    [group] = [i for i in view.items if isinstance(i, Marked) and i.tag == "OutlineCrown"]
    [outline] = group.items
    assert isinstance(outline, Polyline) and outline.style == "outline" and outline.closed
    return outline.points


def test_side_outline_corners_by_hand():
    """FR-18: at the defaults the Side view's crown is a rectangle, 20 mm along the steering
    axis down from the crown race and 28.6 + 8 = 36.6 mm across it (the steerer's OD, wider than the
    blade's 25.4, plus two walls), centered on the axis. The
    axis rises at the head angle 73 degrees to the rear: up = (-cos, sin), forward across it
    (sin, cos); from the crown race at the frame's own numbers."""
    values = defaults()
    frame, problems = check(values)
    assert problems == []
    rx, _, rz = frame.nodes["crown_race"]
    hta = math.radians(values["head_angle"])
    up, fwd = (-math.cos(hta), math.sin(hta)), (math.sin(hta), math.cos(hta))
    half, low = 36.6 / 2, 20.0
    want = [(rx - half * fwd[0], rz - half * fwd[1]), (rx + half * fwd[0], rz + half * fwd[1]),
            (rx + half * fwd[0] - low * up[0], rz + half * fwd[1] - low * up[1]),
            (rx - half * fwd[0] - low * up[0], rz - half * fwd[1] - low * up[1])]
    got = _crown_outline(side_view(frame, bb_shell_od=values["bb_shell_od"]))
    assert len(got) == 4
    assert [c for p in sorted(got) for c in p] == pytest.approx(
        [c for p in sorted(want) for c in p], abs=1e-9)


def test_side_outline_is_as_deep_as_the_wider_of_blade_and_steerer():
    """FR-18: across the axis the outline is the wider of the blade's and the steerer's ODs at
    their crown ends, plus 8 mm: a blade tapered to 22 at the crown (steerer 28.6 wider), a blade
    of 40 (wider than the steerer's 28.6), and a steerer tapered to 38.1 at the crown."""
    cases = {
        "blade 22 at the crown": (dict(fork_blade_taper_end="crown", fork_blade_taper_od=22.0,
                                       fork_blade_taper_length=120.0), 28.6 + 8.0),
        "blade 40": (dict(fork_blade_od=40.0, fork_blade_taper_od=40.0,
                          fork_blade_spacing_crown=90.0), 40.0 + 8.0),
        "steerer 38.1 at the crown": (dict(steerer_taper_end="crown", steerer_taper_od=38.1,
                                           steerer_taper_length=150.0), 38.1 + 8.0),
        # W decides, not the blade's OD at the crown end (25, which would give 36.6): the blade
        # of 35 is 35 wide again where it leaves the bottom face, 20 mm down.
        "blade 35 to 25 at the crown": (dict(fork_blade_od=35.0, fork_blade_taper_end="crown",
                                             fork_blade_taper_od=25.0,
                                             fork_blade_taper_length=20.0,
                                             fork_blade_spacing_crown=80.0), 35.0 + 8.0),
    }
    for name, (changes, across) in cases.items():
        values = dict(straight_defaults(), **changes)
        frame, problems = check(values)
        assert problems == [], name
        a, b, c, d = _crown_outline(side_view(frame))
        assert math.dist(a, b) == pytest.approx(across, abs=1e-9), name
        assert math.dist(b, c) == pytest.approx(20.0, abs=1e-9), name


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
    # The refusal reads the blade's OD at the crown end, whatever the taper does below it.
    ({"fork_blade_taper_end": "crown", "fork_blade_taper_od": 22.0,
      "fork_blade_taper_length": 60.0}, 52.6),
    ({"fork_blade_taper_end": "crown", "fork_blade_taper_od": 32.0,
      "fork_blade_taper_length": 100.0}, 62.6),
    # A taper at the other end leaves the crown end's OD alone.
    ({"steerer_taper_end": "top", "steerer_taper_od": 20.0, "steerer_taper_length": 80.0}, 56.0),
])
def test_the_edge_follows_the_ods_at_the_crown(changes, edge):
    """FR-5: both ODs are taken with the tapers applied, at the crown end: the edge moves with
    them, 0.01 mm under it is refused and the edge itself is not."""
    assert _problems(fork_blade_spacing_crown=edge, **changes) == []
    assert _problems(fork_blade_spacing_crown=round(edge - 0.01, 2), **changes) != []


# --- The warning: a socket wider than the blade's end comes near the steerer (FR-5) -----------

WARNED = "Fork blade sockets come within 2 mm of the steerer at the crown"
PROBES = [(10.0, 20.0, 41.0), (16.0, 40.0, 47.0)]


def _warnings(**changes):
    frame, problems = check(dict(defaults(), **changes))
    assert problems == [], [p.message for p in problems]
    return [w for w in frame.warnings if w.message.startswith(WARNED)], frame


def _hand_edge(**changes):
    """The least spacing (two decimals) that clears W + the steerer's OD + 2 mm, with W by hand
    (`_socket_od`) on the frame at that spacing, settled in a few rounds (the blades' lean, which
    sets W, moves a little with the spacing)."""
    spacing = 56.0
    for _ in range(4):
        values = dict(defaults(), fork_blade_spacing_crown=spacing, **changes)
        frame, problems = check(values)
        assert problems == []
        _, leg = _ends(frame, "fork_blade_l")
        need = _socket_od(values, leg, _up(frame)) + _steerer_od(frame) + 2.0
        spacing = math.ceil(need * 100 - 1e-6) / 100
    return spacing


@pytest.mark.parametrize("taper_od, length, spacing", PROBES)
def test_a_steep_crown_taper_is_warned_not_refused(taper_od, length, spacing):
    """FR-5: a blade tapered to 10 over 20 mm is 25.4 wide again at the bottom face, so at 41 mm
    its socket cuts 6.5 mm into the steerer's bore (a 16 over 40 one, 1.15 mm, at 47): the
    refusal reads the blade's OD at the crown end (10 or 16, so 40.6 or 46.6 mm clear them), so
    both build, with the one warning, and no other. Both get their drawings and STL."""
    changes = dict(fork_blade_taper_end="crown", fork_blade_taper_od=taper_od,
                   fork_blade_taper_length=length, fork_blade_spacing_crown=spacing)
    assert _problems(**changes) == []
    frame, problems = check(dict(defaults(), **changes))
    assert problems == [] and frame is not None
    [warning] = frame.warnings
    assert warning.message.startswith(WARNED)
    assert "widest OD in its socket" in warning.message
    assert warning.params == ("fork_blade_spacing_crown", "fork_blade_od",
                              "fork_blade_taper_end", "fork_blade_taper_od",
                              "fork_blade_taper_length", "steerer_od")


def test_the_warning_reads_like_the_refusal():
    """FR-5: the warning gives the spacing, W, the steerer's OD and their sum with 2 mm, and
    names the refusal's inputs (the blade's taper inputs among them when it tapers)."""
    [warning], _ = _warnings(fork_blade_taper_end="crown", fork_blade_taper_od=10.0,
                             fork_blade_taper_length=20.0, fork_blade_spacing_crown=41.0)
    assert warning.message == (
        "Fork blade sockets come within 2 mm of the steerer at the crown: their centers are 41 "
        "mm apart, less than the blade's widest OD in its socket (25.4 mm) plus the steerer OD "
        "at the crown (28.6 mm) plus 2 mm, 56 mm (fork_blade_spacing_crown, fork_blade_od, "
        "fork_blade_taper_end, fork_blade_taper_od, fork_blade_taper_length, steerer_od).")


def test_the_warning_edge_is_w_plus_the_steerer_plus_2():
    """FR-5: a blade tapered smaller at the crown (22 over 60) has W 23.1 at the bottom face and
    B 22 at its end: spacings under B + 28.6 + 2 = 52.6 are refused; from there to the edge at W
    + 28.6 + 2 (by hand) they are warned; the edge itself and over it are not, and 0.01 under it
    is."""
    changes = dict(fork_blade_taper_end="crown", fork_blade_taper_od=22.0,
                   fork_blade_taper_length=60.0)
    edge = _hand_edge(**changes)
    assert 52.6 < edge < 54.0
    assert _warnings(fork_blade_spacing_crown=edge, **changes)[0] == []
    assert _warnings(fork_blade_spacing_crown=round(edge - 0.01, 2), **changes)[0] != []
    assert _warnings(fork_blade_spacing_crown=52.6, **changes)[0] != []
    assert _problems(fork_blade_spacing_crown=52.6, **changes) == []
    assert _problems(fork_blade_spacing_crown=52.59, **changes) != []


def test_no_warning_for_an_untapered_blade_at_the_refusal_edge():
    """FR-5: W = B for a blade with no taper at the crown, so at the refusal's edge (56 mm) and
    over it there is no warning; the defaults have no problem and no warning."""
    assert _warnings(fork_blade_spacing_crown=56.0)[0] == []
    frame, problems = check(defaults())
    assert problems == [] and frame.warnings == ()


def test_a_blade_larger_toward_the_crown_is_not_warned_for_its_end():
    """FR-5: tapered larger toward the crown (32 over 100), the OD at the race is B = 32 but W is
    the smaller OD at the floor (31.67), so the warning's edge is under the refusal's (62.6)."""
    changes = dict(fork_blade_taper_end="crown", fork_blade_taper_od=32.0,
                   fork_blade_taper_length=100.0)
    assert _warnings(fork_blade_spacing_crown=62.6, **changes)[0] == []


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
