# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The seat stay offset over the whole seat tube (PRD 5.2, FR-5): negative up the seat tube
extension, and past 300 down toward the BB. The real limits are two refusals: the stay's solid
at least 1 mm below the seat tube's top end (along its axis), and at least 1 mm from the BB
shell's outer surface.

Every expected value is a hand construction from the inputs (the seat tube's axis from the
seat angle, the cap's rim, the shell as a cylinder, distances by dense sampling). Where a
limit is found by bisection on that hand oracle, the bisection only locates it; the check is
then made a hair either side of it.
"""

import json
import math
from pathlib import Path

import pytest
from data.seat_stay_offset_cases import CASES, fingerprint_fresh
from dropout_frames import STRAIGHT_STAYS

from sabcad.params import by_name
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.validate import check, validate

SEAT = math.radians(73.0)  # the default seat angle
UP = (-math.cos(SEAT), 0.0, math.sin(SEAT))  # up the seat tube, by hand
LENGTH = 540.0  # seat_tube_length, default
EXTENSION = 60.0  # the brief's seat_tube_extension for the cases here
CTC = LENGTH - EXTENSION  # BB to the top tube joint along the seat tube
R_STAY = 8.0  # the default seat_stay_od / 2
HAIR = 0.002  # mm: a hair either side of a found limit
BASELINE = json.loads((Path(__file__).parent / "data" / "seat_stay_offset_baseline.json")
                      .read_text())


def vals(**changes):
    return {**straight_defaults(), "seat_tube_extension": EXTENSION, **changes}


def ok(**changes):
    frame, problems = check(vals(**changes))
    assert not problems, [p.message for p in problems]
    return frame


def refused(**changes):
    frame, problems = check(vals(**changes))
    assert frame is None and problems
    return problems


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def unit(a):
    n = math.sqrt(dot(a, a))
    return tuple(x / n for x in a)


def bisect(f, low, high):
    """The point in [low, high] where f changes sign (f(low) < 0 < f(high) or the reverse)."""
    flow = f(low)
    for _ in range(60):
        mid = (low + high) / 2
        if (f(mid) < 0) == (flow < 0):
            low = mid
        else:
            high = mid
    return (low + high) / 2


# ---- the range -------------------------------------------------------------------------------

def test_static_range_is_minus_300_to_2000():
    p = by_name("seat_stay_offset")
    assert (p.minimum, p.maximum) == (-300, 2000)


def test_hellenic_offset_range_is_unchanged():
    p = by_name("hellenic_offset")
    assert (p.minimum, p.maximum) == (0, 300)


def test_the_range_alone_is_enforced_by_validate():
    assert validate(vals(seat_stay_offset=-300.01)) != []
    assert validate(vals(seat_stay_offset=2000.01)) != []
    assert validate(vals(seat_stay_offset=-10)) == []
    assert validate(vals(seat_stay_offset=1000)) == []


# ---- a negative offset places the stay's top node above the joint ------------------------------

@pytest.mark.parametrize("offset", [-10.0, -25.5])
def test_negative_offset_puts_the_node_above_the_joint_on_the_seat_tube_axis(offset):
    """The node is `-offset` mm up the seat tube from the seat tube / top tube joint, which is
    CTC from the BB: so at (CTC - offset) from the BB along the axis, by hand from the seat angle."""
    frame = ok(seat_stay_offset=offset)
    top, joint = frame.nodes["ss_top"], frame.nodes["st_tt"]
    want = tuple((CTC - offset) * c for c in UP)
    assert top == pytest.approx(want, abs=1e-9)
    assert joint == pytest.approx(tuple(CTC * c for c in UP), abs=1e-9)
    above = tuple(t - j for t, j in zip(top, joint))
    assert above == pytest.approx(tuple(-offset * c for c in UP), abs=1e-9)
    assert above[2] > 0  # above the joint


# ---- the seat tube's top end ---------------------------------------------------------------

def rim_top_clearance(values):
    """Hand oracle: how far (mm) below the seat tube's top end the highest point of a capped or
    butted stay's solid is, along the seat tube axis. The stay is a cylinder of radius r ending
    in a plane through its top node L with unit normal n: the highest point of the end face is
    on its rim, u.L + r sqrt(1 - (u.n)^2), u the axis."""
    nodes = solve(values).nodes
    top, dropout = nodes["ss_top_l"], nodes["ss_dropout_l"]
    leg = unit(tuple(d - t for t, d in zip(top, dropout)))  # from the node into the stay
    angle = math.radians(values["ss_cap_angle"]) if values["ss_top_style"] == "capped" else 0.0
    down = unit(tuple(leg[2] * x - z for x, z in zip(leg, (0, 0, 1))))
    n = tuple(math.cos(angle) * x + math.sin(angle) * d for x, d in zip(leg, down))
    r = values["seat_stay_od"] / 2
    highest = dot(top, UP) + r * math.sqrt(1 - dot(UP, n) ** 2)
    return values["seat_tube_length"] - highest


@pytest.mark.parametrize("style, angle", [("capped", 0.0), ("capped", 25.0),
                                          ("capped", -25.0), ("butted", 0.0),
                                          ("butted", 25.0)])
def test_top_end_refusal_is_one_millimeter_from_the_stay_solid(style, angle):
    """Capped (with the cap's full extent) and butted stays: the offset at which the stay's
    highest point is exactly 1 mm below the seat tube's top end (found on the hand oracle) is
    accepted a hair beyond it and refused a hair short of it, naming seat_stay_offset and the
    tube length and extension."""
    base = dict(ss_top_style=style, ss_cap_angle=angle)
    limit = bisect(lambda o: rim_top_clearance(vals(seat_stay_offset=o, **base)) - 1.0,
                   -EXTENSION - 10, 0.0)
    assert -EXTENSION < limit < 0
    ok(seat_stay_offset=limit + HAIR, **base)
    problems = refused(seat_stay_offset=limit - HAIR, **base)
    assert len(problems) == 1
    assert {"seat_stay_offset", "seat_tube_length", "seat_tube_extension"} <= set(
        problems[0].params)
    assert "top end" in problems[0].message
    assert "1 mm" in problems[0].message


def test_a_cap_tilt_moves_the_limit_by_its_extent():
    """The cap's full extent counts: a 25 degree cap needs a larger offset than a square end
    on the same stay, by the hand oracle's difference."""
    square = bisect(lambda o: rim_top_clearance(vals(seat_stay_offset=o, ss_cap_angle=0.0))
                    - 1.0, -EXTENSION - 10, 0.0)
    tilted = bisect(lambda o: rim_top_clearance(vals(seat_stay_offset=o, ss_cap_angle=25.0))
                    - 1.0, -EXTENSION - 10, 0.0)
    assert abs(tilted - square) > 1.0
    ok(seat_stay_offset=tilted + HAIR, ss_cap_angle=25.0)
    refused(seat_stay_offset=tilted - HAIR, ss_cap_angle=25.0)


def test_wraparound_top_end_limit_is_the_ring_tube():
    """A wrap-around's highest point is its ring tube's top: the ring lies in the plane square to
    the seat tube through L, so the tube reaches r above it. By hand the clearance is
    extension + offset - r, so the limit is offset = 1 + r - extension = -51."""
    limit = 1 + R_STAY - EXTENSION
    wrap = dict(ss_top_style="wraparound")
    ok(seat_stay_offset=limit + HAIR, **wrap)
    problems = refused(seat_stay_offset=limit - HAIR, **wrap)
    assert any("seat_stay_offset" in p.params and "top end" in p.message for p in problems)


# ---- a wrap-around above the top tube -------------------------------------------------------

def ring_gap_to_top_tube(offset):
    """Hand oracle: the least surface gap between the wrap's ring (center L, radius s/2, square
    to the seat tube) and the top tube, by dense sampling of the ring against the tube's center
    line (joint to head tube), less both radii."""
    v = vals(ss_top_style="wraparound", seat_stay_offset=offset)
    nodes = solve(v).nodes
    center = nodes["ss_top"]
    s = v["seat_tube_od"] + v["seat_stay_od"] - 2 * v["ss_overlap"]
    forward = (math.sin(SEAT), 0.0, math.cos(SEAT))
    a, b = nodes["st_tt"], nodes["tt_ht"]
    ab = tuple(q - p for p, q in zip(a, b))
    best = math.inf
    for i in range(0, 1801):  # the ring's half, left to right through the front
        phi = math.radians(90 - i * 0.1)
        p = tuple(c + s / 2 * (math.cos(phi) * y + math.sin(phi) * f)
                  for c, y, f in zip(center, (0, 1, 0), forward))
        t = max(0.0, min(1.0, dot(tuple(x - q for x, q in zip(p, a)), ab) / dot(ab, ab)))
        d = math.dist(p, tuple(q + t * w for q, w in zip(a, ab)))
        best = min(best, d)
    return best - (v["top_tube_od"] + v["seat_stay_od"]) / 2


def test_a_wrap_above_the_top_tube_that_is_clear_is_accepted():
    """Offset -35 (35 mm up the extension): the hand oracle's ring gap is well over 1 mm, so
    the wrap passes the top tube's junction and is accepted."""
    assert ring_gap_to_top_tube(-35.0) > 5.0
    ok(ss_top_style="wraparound", seat_stay_offset=-35.0)


def test_a_wrap_above_the_top_tube_that_hits_it_is_refused():
    """Offset -10: the ring's surface is inside the top tube by the hand oracle, and the wrap's
    own top tube refusal (Task 1) still names the tube."""
    assert ring_gap_to_top_tube(-10.0) < 0
    problems = refused(ss_top_style="wraparound", seat_stay_offset=-10.0)
    assert any("top tube" in p.message and "seat_stay_offset" in p.params for p in problems)


# ---- the BB shell ---------------------------------------------------------------------------

def stay_gap_to_bb_shell(offset):
    """Hand oracle: the least surface gap between a straight seat stay (radius 8, left side,
    from its top node to its dropout node) and the BB shell, a cylinder along y of the shell's
    OD and width centered on the BB, by dense sampling: the distance to the finite cylinder at
    each point, less the stay's radius."""
    v = vals(seat_stay_offset=offset, **STRAIGHT_STAYS)
    nodes = solve(v).nodes
    a, b = nodes["ss_top_l"], nodes["ss_dropout_l"]
    radius, half = v["bb_shell_od"] / 2, v["bb_shell_width"] / 2
    best = math.inf
    for i in range(0, 20001):
        t = i / 20000
        x, y, z = (p + t * (q - p) for p, q in zip(a, b))
        d = math.hypot(max(0.0, math.hypot(x, z) - radius), max(0.0, abs(y) - half))
        best = min(best, d)
    return best - v["seat_stay_od"] / 2


@pytest.mark.parametrize("style", ["capped", "butted"])
def test_bb_refusal_is_one_millimeter_from_the_shell(style):
    """The offset at which the stay's solid is exactly 1 mm from the BB shell's outer surface
    (found on the hand oracle) is accepted a hair short of it and refused a hair beyond it,
    naming the shell's inputs."""
    base = dict(STRAIGHT_STAYS, ss_top_style=style)
    limit = bisect(lambda o: stay_gap_to_bb_shell(o) - 1.0, CTC - 60, CTC - 10)
    assert CTC - 60 < limit < CTC - 10
    ok(seat_stay_offset=limit - HAIR, **base)
    problems = refused(seat_stay_offset=limit + HAIR, **base)
    assert len(problems) == 1
    assert {"seat_stay_offset", "bb_shell_od", "bb_shell_width"} <= set(problems[0].params)
    assert "BB shell" in problems[0].message and "1 mm" in problems[0].message


def test_a_wrap_down_at_the_bb_is_refused():
    """A wrap-around low on the seat tube is refused, and the BB refusal is among the reasons
    when it reaches the shell."""
    problems = refused(ss_top_style="wraparound", seat_stay_offset=CTC - 20)
    assert any("seat_stay_offset" in p.params for p in problems)


# ---- beyond 300 ------------------------------------------------------------------------------

def test_an_offset_past_300_that_clears_everything_is_accepted():
    """A tall frame (seat tube 800 mm, extension 20): the stays join 400 mm down the seat tube,
    far from the top and the BB, and the design is accepted: past the old cap, by the new
    range."""
    v = dict(vals(), seat_tube_length=800.0, seat_tube_extension=20.0, seat_stay_offset=400.0)
    frame, problems = check(v)
    assert not problems, [p.message for p in problems]
    assert frame.nodes["ss_top"] == pytest.approx(
        tuple((780.0 - 400.0) * c for c in UP), abs=1e-9)


def test_offset_beyond_the_seat_tube_is_still_refused_with_a_negative_neighbor():
    """The existing refusal (offset beyond the seat tube's BB-to-joint length) is unchanged,
    and does not fire for a negative offset (the sign of `offset > ctc` is right): the 1 degree
    near-parallel refusal is checked beside it below."""
    problems = refused(seat_stay_offset=CTC + 1)
    assert any("must not exceed the seat tube length" in p.message for p in problems)
    ok(seat_stay_offset=-10.0)


def test_near_parallel_refusal_still_applies_above_the_joint():
    """A stay within 1 degree of the seat tube's direction has no miter (FR-5a). On a long seat
    tube with the stays' top and dropout spacings close and the rear axle put on the seat tube's
    line (z = bb_drop gives x = -bb_drop / tan(seat angle), so the chainstay is the distance
    from the BB to that point), the stay's angle to the axis is by hand under 1 degree; with its
    node above the joint (offset -50) or below it (offset 50) it is refused, naming the stay's
    inputs and the offset."""
    on_line = math.hypot(70.0 / math.tan(SEAT), 70.0)
    base = dict(seat_tube_length=1500.0, seat_tube_extension=100.0, ss_overlap=1.0,
                seat_tube_od=60.0, top_tube_length=1100.0, rear_old=90.0, ss_spacing_dropout=96.0, cs_spacing_dropout=96.0,
                chainstay_length=on_line)
    for offset in (-50.0, 50.0):
        v = vals(seat_stay_offset=offset, **base)
        up = 1400.0 - offset  # the node's distance from the BB along the axis
        # The top spacing is 60 + 16 - 2 * 1 = 74; the dropout end's is 96.
        top = (-math.cos(SEAT) * up, 37.0, math.sin(SEAT) * up)
        axle = (-70.0 / math.tan(SEAT), 48.0, 70.0)  # the stay's dropout end, by hand
        leg = unit(tuple(a - t for t, a in zip(top, axle)))
        assert math.degrees(math.acos(abs(dot(leg, UP)))) < 1.0  # parallel, by hand
        frame, problems = check(v)
        assert frame is None
        assert any("seat_stay_offset" in p.params and "chainstay_length" in p.params
                   and "parallel" in p.message for p in problems), [p.message for p in problems]


# ---- the polyline slack ---------------------------------------------------------------------

@pytest.mark.parametrize("radius", [16.0, 100.0, 200.0])
def test_a_valid_wrap_at_any_join_radius_is_accepted(radius):
    """A wrap at the join radius's top of range (200 mm: an arc of 1 degree steps is off its
    chords by 0.0076 mm there, more than the old 0.002 mm slack) clears the seat tube as its
    inputs say it should, and is accepted."""
    ok(ss_top_style="wraparound", seat_stay_offset=120.0, ss_wrap_radius=radius)


# ---- no format change --------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(CASES))
def test_existing_designs_are_byte_identical(name, tmp_path):
    """No format change: designs inside the old range (numbers text, the PDF's pages, the Side
    SVG and the STL) keep the fingerprints recorded before the range grew. The numbers and the
    Side SVG (less the crown's outline group) are as first recorded; the PDF's and the STL's
    were re-recorded for the flat crown (FR-10, FR-18), which adds the outline and changes the
    crown and blade parts only (tests/test_crown.py); the PDFs again for the dropouts in the
    Side view and the stays' ends (FR-18, FR-19), which add the dropout outlines and cut the
    stays' and blades' outlines at their tangs, and take away the stay note (FR-20): the
    numbers, the Side SVG (which draws no dropout) and the STL are as first recorded."""
    got = fingerprint_fresh(name, tmp_path)
    assert got == BASELINE[name]
