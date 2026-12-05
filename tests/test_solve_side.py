# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Side-view solver tests: PRD 5.3 solving steps and derived numbers."""

import math

import pytest

from data.reference_frames import (
    HW1,
    PUBLISHED_FRAMES,
    PUBLISHED_TOLERANCE,
    actual_top_tube,
)
from sabcad.solve import SolveError, solve

MAIN_TUBES = {
    "top_tube": ("st_tt", "tt_ht"),
    "down_tube": ("bb", "dt_ht"),
    "seat_tube": ("bb", "seat_tube_top"),
    "head_tube": ("head_tube_bottom", "head_tube_top"),
}


def test_hw1_nodes_and_numbers():
    """PRD 5.3, FR-6: HW-1 nodes and every derived number match the hand-worked example."""
    frame = solve(HW1["values"])
    tol = HW1["tolerance"]
    assert frame.layout == "diamond"
    assert frame.nodes["bb"] == (0.0, 0.0, 0.0)
    for name, (x, z) in HW1["nodes"].items():
        node = frame.nodes[name]
        assert node[1] == 0.0, name
        assert node[0] == pytest.approx(x, abs=tol), name
        assert node[2] == pytest.approx(z, abs=tol), name
    for name, expected in HW1["numbers"].items():
        assert frame.numbers[name] == pytest.approx(expected, abs=tol), name
    # Seat tube top: seat_tube_length along the seat tube line (PRD 5.2).
    sa = math.radians(73.0)
    top = frame.nodes["seat_tube_top"]
    assert top[0] == pytest.approx(-540 * math.cos(sa), abs=tol)
    assert top[2] == pytest.approx(540 * math.sin(sa), abs=tol)


def test_hw1_tubes_and_tube_lengths():
    """PRD 5.3: the four main tubes, their end nodes, sizes and tube_length numbers."""
    values = HW1["values"]
    frame = solve(values)
    tubes = {t.name: t for t in frame.tubes}
    assert set(MAIN_TUBES) <= set(tubes)  # PRD 5.4 adds stays, fork blades, steerer
    for name, (start, end) in MAIN_TUBES.items():
        tube = tubes[name]
        assert (tube.start, tube.end) == (start, end)
        assert tube.od == values[f"{name}_od"]
        assert tube.wall == values[f"{name}_wall"]
        expected = math.dist(frame.nodes[start], frame.nodes[end])
        assert frame.numbers[f"tube_length:{name}"] == pytest.approx(expected, abs=1e-9)
    assert frame.numbers["tube_length:top_tube"] == pytest.approx(550.0, abs=0.01)
    assert frame.numbers["tube_length:seat_tube"] == pytest.approx(540.0, abs=0.01)
    assert frame.numbers["tube_length:head_tube"] == pytest.approx(140.0, abs=0.01)
    assert frame.numbers["tube_length:down_tube"] == pytest.approx(615.402, abs=0.01)


@pytest.mark.parametrize("ref", PUBLISHED_FRAMES, ids=lambda r: r["name"])
def test_published_frames(ref):
    """PRD 7: trail, effective top tube, front center and wheelbase match published charts.

    top_tube_length comes from the published reach and stack (actual_top_tube), so reach
    and stack are not checked here: they are reproduced by construction.
    """
    values = dict(ref["values"])
    values["top_tube_length"] = actual_top_tube(values, ref["reach"], ref["stack"])
    frame = solve(values)
    for name, published in ref["published"].items():
        assert frame.numbers[name] == pytest.approx(
            published, abs=PUBLISHED_TOLERANCE[name]), name


def test_unequal_wheels():
    """PRD 5.1, 5.3 step 2: unequal radii raise the front axle; trail uses the front radius."""
    values = dict(HW1["values"], front_wheel_radius=370.0)
    frame = solve(values)
    ha = math.radians(72.0)
    assert frame.nodes["front_axle"][2] == pytest.approx(70 + 30, abs=0.01)
    assert frame.numbers["trail"] == pytest.approx(
        (370 * math.cos(ha) - 45) / math.sin(ha), abs=0.01)
    assert frame.numbers["bb_height"] == pytest.approx(340 - 70, abs=0.01)


def test_no_solution_raises():
    """PRD 5.3 steps 5-6, FR-5: no real front-end position is an error naming the inputs.

    With HW-1 inputs the top tube/head tube intersection sits 33.63 mm above the seat
    tube/top tube intersection, so any top_tube_length below that has no solution.
    (top_tube_length = 50 still has a real root under PRD 5.3.)
    """
    values = dict(HW1["values"], top_tube_length=30.0)
    with pytest.raises(SolveError) as info:
        solve(values)
    assert "top_tube_length" in info.value.params
    assert isinstance(info.value, ValueError)


@pytest.mark.parametrize("overrides, param", [
    ({"bb_drop": 420.0, "chainstay_length": 420.0}, "bb_drop"),
    ({"fork_rake": 370.0, "fork_length": 370.0}, "fork_rake"),
    ({"head_tube_length": 0.0}, "head_tube_length"),
])
def test_impossible_inputs_raise(overrides, param):
    """PRD 5.3 steps 1, 3 and 6, FR-5: no rear axle, no fork, or a zero-length tube is an
    error naming the inputs, never a math domain error or a silent bad frame."""
    with pytest.raises(SolveError) as info:
        solve(dict(HW1["values"], **overrides))
    assert param in info.value.params
