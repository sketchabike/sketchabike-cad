# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""A bend must leave the dropout tang on the first straight leg (FR-5, FR-11; curves plan,
Task 5 fix). The first arc's start, in mm along the tube from its dropout node, comes from the
classical tangent-arc formula written out here (leg to the bend vertex, less R tan(turn / 2)),
never from the code under test; the limit is the tang distance + 1 mm, as for F1.
"""

import math

import pytest

from sabcad.curves import bend_axes
from sabcad.dropouts import TANG_DISTANCE
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.validate import check, dropout_problems, first_arc_start

OFFSET, RADIUS = 20.0, 150.0
CASES = {
    "chainstay": dict(plane=0.0, rake=False, plural="chainstays", end="rear"),
    "fork_blade": dict(plane=90.0, rake=True, plural="fork blades", end="front"),
}


def arc_start(base, pos, **extra):
    """Distance from the left tube's dropout node to where its first arc starts, for one
    bend at `pos` with OFFSET and RADIUS: |dropout to vertex| - R tan(turn / 2)."""
    case = CASES[base]
    values = dict(straight_defaults(), **{f"{base}_bend1_pos": pos, f"{base}_bend1_offset": OFFSET,
                                 f"{base}_bend1_plane": case["plane"],
                                 f"{base}_bend1_radius": RADIUS}, **extra)
    frame = solve(values)
    t = next(t for t in frame.tubes if t.name == f"{base}_l")
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    rake = None
    if case["rake"]:
        bottom, top = frame.nodes["crown_race"], frame.nodes["head_tube_top"]
        n = math.dist(bottom, top)
        rake = ((top[2] - bottom[2]) / n, 0.0, -(top[0] - bottom[0]) / n)
    out, up = bend_axes(a, b, side=1, rake=rake)
    chord = math.dist(a, b)
    axis = [(q - p) / chord for p, q in zip(a, b)]
    phi = math.radians(case["plane"])
    v = [p + pos * c + OFFSET * (math.cos(phi) * o + math.sin(phi) * u)
         for p, c, o, u in zip(a, axis, out, up)]
    d1 = [x - p for x, p in zip(v, a)]
    leg = math.sqrt(sum(x * x for x in d1))
    d2 = [q - x for x, q in zip(v, b)]
    d2n = math.sqrt(sum(x * x for x in d2))
    cosine = sum(x * y for x, y in zip(d1, d2)) / (leg * d2n)
    return leg - RADIUS * math.tan(math.acos(cosine) / 2), values


def pos_for(base, start):
    """The bend position whose first arc starts `start` mm from the dropout (bisection;
    the arc starts later as the bend moves away)."""
    lo, hi = 20.0, 300.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if arc_start(base, mid)[0] < start:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def problem_messages(values):
    _, problems = check(values)
    return [p.message for p in problems]


@pytest.mark.parametrize("base", list(CASES))
def test_tang_on_an_arc_is_refused_just_inside_the_limit(base):
    """FR-5: a first arc that starts less than the tang distance + 1 mm from the dropout is
    refused, in F1's wording, naming the style input first, then the first bend's position, radius and offset."""
    tang = TANG_DISTANCE[base]
    pos = pos_for(base, tang + 1.0) - 0.05
    start, values = arc_start(base, pos)
    assert start < tang + 1.0
    case = CASES[base]
    names = (f"{case['end']}_dropout", f"{base}_bend1_pos", f"{base}_bend1_radius",
             f"{base}_bend1_offset")
    assert problem_messages(values) == [
        f"The {case['plural']}' first bend starts {start:.1f} mm from the dropout along the "
        f"tube; the {case['end']} dropout's {tang:g} mm tang needs more than {tang + 1:g} mm "
        f"({', '.join(names)})."]
    _, problems = check(values)
    assert problems[0].params == names


@pytest.mark.parametrize("base", list(CASES))
def test_tang_on_the_first_leg_is_allowed_just_outside_the_limit(base):
    """FR-5: a first arc starting more than the tang distance + 1 mm from the dropout is
    not refused."""
    tang = TANG_DISTANCE[base]
    pos = pos_for(base, tang + 1.0) + 0.05
    start, values = arc_start(base, pos)
    assert start > tang + 1.0
    assert problem_messages(values) == []


@pytest.mark.parametrize("base", list(CASES))
def test_a_plate_dropout_has_no_tang_to_protect(base):
    """FR-11: with the `plate` style the same bend, close to the dropout, is not refused."""
    tang = TANG_DISTANCE[base]
    pos = pos_for(base, tang + 1.0) - 0.05
    _, values = arc_start(base, pos, rear_dropout="plate", front_dropout="plate")
    assert problem_messages(values) == []


def test_with_two_bends_the_first_one_is_named():
    """FR-5: with two bends (bend 2 is always the farther), the first, nearest the dropout, is
    the one named."""
    tang = TANG_DISTANCE["chainstay"]
    pos = pos_for("chainstay", tang - 10.0)  # well inside, whatever the next bend does to it
    assert pos >= 20.0
    values = dict(straight_defaults(), chainstay_bend1_pos=pos, chainstay_bend1_offset=OFFSET,
                  chainstay_bend1_plane=0.0, chainstay_bend1_radius=RADIUS,
                  chainstay_bend2_pos=250.0, chainstay_bend2_offset=-10.0,
                  chainstay_bend2_plane=0.0, chainstay_bend2_radius=RADIUS)
    _, problems = check(values)
    [problem] = [p for p in problems if "first bend starts" in p.message]
    assert problem.params == ("rear_dropout", "chainstay_bend1_pos", "chainstay_bend1_radius",
                              "chainstay_bend1_offset")


def test_a_tube_that_trips_f2_and_f3_gets_only_f2():
    """FR-5: the dropout rules are F1, then F2, then F3, one problem per tube: a chainstay
    whose slot runs into it (F2, BB drop 210 on a 250 mm chainstay) and whose first
    arc starts on the tang (F3) is refused for the slot only."""
    values = dict(straight_defaults(), chainstay_length=250, bb_drop=210, chainstay_taper_length=0.0,
                  seat_stay_taper_length=0.0, chainstay_bend1_pos=25.0,
                  chainstay_bend1_offset=20.0, chainstay_bend1_radius=40.0)
    frame = solve(values)
    assert first_arc_start(frame, "chainstay") < TANG_DISTANCE["chainstay"] + 1.0  # F3 applies
    messages = [p.message for p in dropout_problems(values, frame)]
    assert len(messages) == 1 and "axle slot runs into the chainstay" in messages[0]
