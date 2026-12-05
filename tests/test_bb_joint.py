# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""BB joint geometry tests: the chainstay inset at the shell face, and the center spacing at
the BB that gives it (PRD 5.4, FR-5)."""

import itertools
import math

import pytest

from sabcad.bb_joint import (_SPACING_SAMPLES, INSET_PARAMS, chainstay_inset,
                               spacing_for_inset)
from sabcad.model import SolveError
from sabcad.params import defaults
from sabcad.solve import solve

# The PRD-default geometry (5.2). The reference values below were measured for it by an
# independent script.
GEOMETRY = {
    "bb": (0.0, 0.0, 0.0),
    "rear_axle": solve(defaults()).nodes["rear_axle"],
    "cs_spacing_dropout": 141.0,
    "chainstay_od": 22.2,
    "bb_shell_od": 38.0,
    "bb_shell_width": 68.0,
}
# A refusal that depends on the chainstays' splay (chainstays too short for a defined inset,
# or an inset out of reach) also names the inputs that set it: their length and the BB drop.
SPLAY_PARAMS = INSET_PARAMS + ("chainstay_length", "bb_drop")
# A chainstay at least as wide as the shell: only the two sizes are involved.
WIDE_PARAMS = ("chainstay_od", "bb_shell_od")
WIDE = ("chainstay is at least as wide as the BB shell, so its joint on the shell is not "
        "defined")

# chainstay_od, bb_shell_width, bb_shell_od across their ranges. The joint is defined only
# for a chainstay narrower than the shell.
SIZES = list(itertools.product((10, 22.2, 60), (60, 68, 120), (20, 38, 60)))
DEFINED_SIZES = [size for size in SIZES if size[0] < size[2]]
TOO_WIDE_SIZES = [size for size in SIZES if size[0] >= size[2]]


def _sized(chainstay_od: float, bb_shell_width: float, bb_shell_od: float) -> dict:
    return dict(GEOMETRY, chainstay_od=chainstay_od, bb_shell_width=bb_shell_width,
                bb_shell_od=bb_shell_od)


def _sampled_insets(geometry: dict) -> tuple[list[float], list[float]]:
    """The spacings spacing_for_inset samples across [chainstay_od, 2 * bb_shell_width],
    and their insets."""
    lo, hi = geometry["chainstay_od"], 2 * geometry["bb_shell_width"]
    n = _SPACING_SAMPLES
    spacings = [lo + (hi - lo) * k / (n - 1) for k in range(n)]
    return spacings, [chainstay_inset(s, **geometry) for s in spacings]


def _strictly_decreasing(values: list[float]) -> bool:
    return all(a > b for a, b in itertools.pairwise(values))


@pytest.mark.parametrize("spacing, inset", [(48, -3.2714), (41.13, -0.0021), (40, 0.5355)])
def test_inset_matches_independent_measurement(spacing, inset):
    """PRD 5.4, FR-5: the inset at the shell face for a given center spacing at the BB."""
    assert chainstay_inset(spacing, **GEOMETRY) == pytest.approx(inset, abs=0.01)


@pytest.mark.parametrize("spacing, inset", [(70, -11.8746), (80, -16.6508), (90, -21.4285)])
def test_converging_inset_matches_independent_measurement(spacing, inset):
    """PRD 5.4, FR-5: the inset for chainstays that converge toward the dropouts
    (cs_spacing_dropout 60, below these spacings)."""
    geometry = dict(GEOMETRY, cs_spacing_dropout=60.0)
    assert chainstay_inset(spacing, **geometry) == pytest.approx(inset, abs=0.01)


@pytest.mark.parametrize("chainstay_od, bb_shell_width, bb_shell_od", DEFINED_SIZES)
def test_inset_accurate_to_closed_form(chainstay_od, bb_shell_width, bb_shell_od):
    """PRD 5.4: the inset is accurate to 1e-4 mm. Oracle: turning the frame about the shell
    axis changes neither the shell nor any y, and makes the chainstay horizontal, spreading
    at slope k = (cs_spacing_dropout - s) / (2 L), L the BB-to-axle distance in x-z. For
    k >= 0 the joint's furthest point is then on the chainstay's side line, at
    s/2 + r * sqrt(1 + k^2) + R * k (r, R the chainstay and shell radii)."""
    geometry = _sized(chainstay_od, bb_shell_width, bb_shell_od)
    x, _, z = geometry["rear_axle"]
    length = math.hypot(x, z)
    top = min(2 * bb_shell_width, geometry["cs_spacing_dropout"])
    for s in (chainstay_od + (top - chainstay_od) * k / 4 for k in range(5)):
        k = (geometry["cs_spacing_dropout"] - s) / (2 * length)
        reach = s / 2 + chainstay_od / 2 * math.sqrt(1 + k * k) + bb_shell_od / 2 * k
        assert chainstay_inset(s, **geometry) == pytest.approx(
            bb_shell_width / 2 - reach, abs=1e-4)


def test_inset_moves_with_the_frame():
    """PRD 5.4: the inset depends on the frame's shape, not where it lies. Moving the BB
    and the rear axle together leaves it unchanged."""
    shift = (10.0, 5.0, -3.0)
    moved = dict(GEOMETRY, bb=shift,
                 rear_axle=tuple(a + b for a, b in zip(GEOMETRY["rear_axle"], shift)))
    assert chainstay_inset(48, **moved) == pytest.approx(chainstay_inset(48, **GEOMETRY),
                                                         abs=1e-9)


@pytest.mark.parametrize("inset, spacing", [(0.5, 40.0747), (0, 41.1255), (-3.27, 47.9971)])
def test_spacing_for_default_inset(inset, spacing):
    """PRD 5.4, FR-5: the center spacing at the BB that gives a requested inset."""
    assert spacing_for_inset(inset, **GEOMETRY) == pytest.approx(spacing, abs=0.01)


@pytest.mark.parametrize("inset", [-20, -3.27, 0, 0.5, 8.9])
def test_round_trip(inset):
    """PRD 5.4: the derived spacing gives the requested inset (found to 1e-6 mm in
    spacing; the inset is accurate to 1e-4 mm)."""
    spacing = spacing_for_inset(inset, **GEOMETRY)
    assert chainstay_inset(spacing, **GEOMETRY) == pytest.approx(inset, abs=1e-4)


@pytest.mark.parametrize("chainstay_od, bb_shell_width, bb_shell_od", DEFINED_SIZES)
def test_inset_strictly_decreasing(chainstay_od, bb_shell_width, bb_shell_od):
    """PRD 5.4, FR-5: across the tube and shell size ranges, either the inset strictly
    decreases as the spacing grows, so each inset has one spacing, or spacing_for_inset
    refuses (an FR-5 problem). It never returns one of several spacings."""
    geometry = _sized(chainstay_od, bb_shell_width, bb_shell_od)
    _, insets = _sampled_insets(geometry)
    if _strictly_decreasing(insets):
        return
    with pytest.raises(SolveError) as error:
        spacing_for_inset((insets[0] + insets[-1]) / 2, **geometry)
    assert error.value.params == SPLAY_PARAMS


@pytest.mark.parametrize("chainstay_od, bb_shell_width, bb_shell_od", TOO_WIDE_SIZES)
def test_wide_chainstay_refused(chainstay_od, bb_shell_width, bb_shell_od):
    """PRD 5.4, FR-5: a chainstay at least as wide as the shell starts partly outside the
    shell's cylinder, so its joint on the shell is not defined: an FR-5 problem, never a
    number. It names only the inputs involved, the chainstay's and the shell's ODs."""
    geometry = _sized(chainstay_od, bb_shell_width, bb_shell_od)
    for call in (lambda: chainstay_inset(2 * bb_shell_width, **geometry),
                 lambda: spacing_for_inset(0, **geometry)):
        with pytest.raises(SolveError) as error:
            call()
        assert error.value.params == WIDE_PARAMS
        assert WIDE in str(error.value)


def test_default_inset_strictly_decreasing():
    """PRD 5.4, FR-5: with the PRD-default sizes the inset strictly decreases as the
    spacing grows."""
    _, insets = _sampled_insets(GEOMETRY)
    assert _strictly_decreasing(insets)


def test_inset_not_decreasing_raises():
    """PRD 5.4, FR-5: when the inset does not strictly decrease across the spacings (here a
    chainstay only 28 mm long), no single spacing gives an inset, and spacing_for_inset
    refuses even an inset between the insets at the two ends. The refusal names the inputs
    that set the chainstay's length."""
    geometry = dict(GEOMETRY, rear_axle=(-28.0, 0.0, 0.0))
    _, insets = _sampled_insets(geometry)
    assert not _strictly_decreasing(insets)
    assert insets[0] > insets[-1]  # so the reachable range alone would not refuse it
    with pytest.raises(SolveError) as error:
        spacing_for_inset((insets[0] + insets[-1]) / 2, **geometry)
    assert error.value.params == SPLAY_PARAMS
    assert "too short" in str(error.value)


def test_unreachable_inset_raises():
    """PRD 5.4, FR-5: an inset no spacing reaches, here one that would make the chainstays
    touch at the BB, is an FR-5 problem that names the reachable range. The range depends on
    the chainstays' splay, so it also names the inputs that set it."""
    highest = chainstay_inset(GEOMETRY["chainstay_od"], **GEOMETRY)
    lowest = chainstay_inset(2 * GEOMETRY["bb_shell_width"], **GEOMETRY)
    assert highest == pytest.approx(9.0024, abs=0.01)
    with pytest.raises(SolveError) as error:
        spacing_for_inset(9.01, **GEOMETRY)
    assert error.value.params == SPLAY_PARAMS
    message = str(error.value)
    assert f"{lowest:.2f}" in message
    assert (f"the largest reachable inset is {highest:.2f} mm, where the chainstays touch "
            f"(spacing {GEOMETRY['chainstay_od']:.2f} mm)") in message


def test_inset_below_reach_raises():
    """PRD 5.4, FR-5: an inset below the reachable range (wider than twice the shell width)
    is an FR-5 problem that names the reachable range, and the inputs that set the splay."""
    lowest = chainstay_inset(2 * GEOMETRY["bb_shell_width"], **GEOMETRY)
    with pytest.raises(SolveError) as error:
        spacing_for_inset(lowest - 0.01, **GEOMETRY)
    assert error.value.params == SPLAY_PARAMS
    assert f"{lowest:.2f}" in str(error.value)


@pytest.mark.parametrize("chainstay_od, bb_shell_width, bb_shell_od",
                         [(130, 60, 140), (120, 60, 130)])
def test_empty_spacing_range_raises(chainstay_od, bb_shell_width, bb_shell_od):
    """PRD 5.4, FR-5: chainstays at least twice the shell width wide leave no spacing in
    [chainstay_od, 2 * bb_shell_width] to search: an FR-5 problem naming only the two inputs
    that set that range."""
    geometry = _sized(chainstay_od, bb_shell_width, bb_shell_od)
    with pytest.raises(SolveError) as error:
        spacing_for_inset(0, **geometry)
    assert error.value.params == ("chainstay_od", "bb_shell_width")
    assert "twice the BB shell width" in str(error.value)


@pytest.mark.parametrize("rear_axle, cs_spacing_dropout, cause", [
    ((0.0, 0.0, 0.0), 40.0, "zero length"),
    ((0.0, 0.0, 0.0), 141.0, "parallel to the BB shell axis"),
])
def test_degenerate_chainstay_raises(rear_axle, cs_spacing_dropout, cause):
    """PRD 5.4, FR-5: a chainstay of zero length, or one along the shell axis, has no
    defined joint: an FR-5 problem, not a crash. The solver never builds these."""
    geometry = dict(GEOMETRY, rear_axle=rear_axle, cs_spacing_dropout=cs_spacing_dropout)
    with pytest.raises(SolveError) as error:
        chainstay_inset(40, **geometry)
    assert error.value.params == INSET_PARAMS
    assert cause in str(error.value)


def test_inset_defined_when_stays_converge():
    """PRD 5.4, FR-5: chainstays that converge toward the dropouts still give a spacing,
    or a clear FR-5 problem; never another exception."""
    geometry = dict(GEOMETRY, cs_spacing_dropout=60)
    try:
        spacing = spacing_for_inset(-20, **geometry)
    except SolveError as error:
        assert set(INSET_PARAMS) <= set(error.params)
        return
    assert spacing > geometry["cs_spacing_dropout"]
    assert chainstay_inset(spacing, **geometry) == pytest.approx(-20, abs=1e-4)
