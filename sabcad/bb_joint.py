# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The chainstay joint on the BB shell (PRD 5.4, FR-5).

The inset is how far a chainstay's joint on the shell lies inside the shell's face plane;
negative is an overhang. The chainstay center spacing at the BB that gives a requested inset is
found by bisection.

Geometry (PRD 5.1, 5.4): x forward, y left, z up; the shell's axis runs along y through the BB.
The left chainstay's center line runs from (bb.x, bb.y + s/2, bb.z) to (rear_axle.x,
rear_axle.y + cs_spacing_dropout/2, rear_axle.z); the right one is its mirror image about the
frame's mid-plane through the BB, so the left one is measured. Each straight line of the
chainstay's outer surface is walked from the BB end toward the dropout; its joint point is
where it leaves the shell's outer cylinder. The inset is bb_shell_width/2 minus the joint's
largest |y - bb.y|. The joint is defined only for a chainstay narrower than the shell, so that
every surface line starts inside the shell's cylinder.
"""

import math

from sabcad.model import SolveError, Vec3

INSET_PARAMS = ("cs_inset_bb", "chainstay_od", "bb_shell_od", "bb_shell_width",
                "cs_spacing_dropout")
# Refusals that depend on the chainstays' splay (chainstays too short for a defined inset, or
# an inset out of reach) also name the inputs that set it: their length and the BB drop.
_SPLAY_PARAMS = INSET_PARAMS + ("chainstay_length", "bb_drop")
# A chainstay at least as wide as the shell involves only the two sizes.
_WIDE_PARAMS = ("chainstay_od", "bb_shell_od")
# The spacings searched run from chainstay_od to twice bb_shell_width: an empty range
# involves only those two.
_BRACKET_PARAMS = ("chainstay_od", "bb_shell_width")

_ANGLE_SAMPLES = 360  # surface lines sampled around the chainstay before refining the best
_ANGLE_TOLERANCE = 1e-12  # rad: golden-section search stops at this bracket width
_SPACING_TOLERANCE = 1e-6  # mm: bisection stops at this bracket width
_SPACING_SAMPLES = 64  # spacings across the bracket checked for a strictly decreasing inset
_INVERSE_GOLDEN = (math.sqrt(5) - 1) / 2


def chainstay_inset(spacing: float, *, bb: Vec3, rear_axle: Vec3, cs_spacing_dropout: float,
                    chainstay_od: float, bb_shell_od: float, bb_shell_width: float) -> float:
    """The chainstay's inset at the shell face (mm) for a center spacing at the BB of
    `spacing`: positive inside the face, negative overhanging it. Accurate to 1e-4 mm.

    Raises SolveError when the joint is not defined: a chainstay at least as wide as the
    shell (chainstay_od and bb_shell_od), or one of zero length or parallel to the shell's
    axis (INSET_PARAMS)."""
    if chainstay_od >= bb_shell_od:
        # Its top and bottom surface lines would start on or outside the shell's cylinder.
        raise _refuse("The chainstay is at least as wide as the BB shell, so its joint on the "
                      "shell is not defined", _WIDE_PARAMS)
    reach = _joint_reach(spacing, bb, rear_axle, cs_spacing_dropout, chainstay_od / 2,
                         bb_shell_od / 2)
    return bb_shell_width / 2 - reach


def spacing_for_inset(inset: float, *, bb: Vec3, rear_axle: Vec3, cs_spacing_dropout: float,
                      chainstay_od: float, bb_shell_od: float, bb_shell_width: float) -> float:
    """The chainstay center spacing at the BB (mm, to 1e-6) that gives `inset`.

    Searched over [chainstay_od, 2 * bb_shell_width]; at the lower end the chainstays touch.
    Raises SolveError when that range is empty (chainstay_od and bb_shell_width), when
    chainstay_inset does,
    when the inset does not strictly decrease across the range (chainstays too short), or
    when no spacing in it gives `inset` (out of reach). The last two depend on the
    chainstays' splay, so they name INSET_PARAMS plus chainstay_length and bb_drop."""
    geometry = {"bb": bb, "rear_axle": rear_axle, "cs_spacing_dropout": cs_spacing_dropout,
                "chainstay_od": chainstay_od, "bb_shell_od": bb_shell_od,
                "bb_shell_width": bb_shell_width}
    lowest, highest = chainstay_od, 2 * bb_shell_width
    if lowest >= highest:
        raise _refuse(f"No chainstay spacing lies between {lowest:.2f} mm, where the "
                      f"chainstays touch, and {highest:.2f} mm, twice the BB shell width",
                      _BRACKET_PARAMS)
    spacings = [lowest + (highest - lowest) * k / (_SPACING_SAMPLES - 1)
                for k in range(_SPACING_SAMPLES)]
    insets = [chainstay_inset(s, **geometry) for s in spacings]
    if any(a <= b for a, b in zip(insets, insets[1:])):
        raise _refuse("The chainstays are too short for a defined inset at the BB shell face: "
                      "it does not fall steadily as they spread, so no single spacing gives it",
                      _SPLAY_PARAMS)
    if not insets[-1] <= inset <= insets[0]:
        raise _refuse(f"Chainstay inset at BB shell face {inset:.2f} mm is out of reach: the "
                      f"smallest reachable inset is {insets[-1]:.2f} mm, and the largest "
                      f"reachable inset is {insets[0]:.2f} mm, where the chainstays touch "
                      f"(spacing {spacings[0]:.2f} mm)", _SPLAY_PARAMS)
    k = next(k for k in range(1, _SPACING_SAMPLES) if insets[k] <= inset)
    low, high = spacings[k - 1], spacings[k]  # inset(low) > inset >= inset(high)
    while high - low > _SPACING_TOLERANCE:
        middle = (low + high) / 2
        if chainstay_inset(middle, **geometry) > inset:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _refuse(message: str, params: tuple[str, ...] = INSET_PARAMS) -> SolveError:
    return SolveError(params, f"{message} ({', '.join(params)}).")


def _joint_reach(spacing: float, bb: Vec3, rear_axle: Vec3, dropout_spacing: float,
                 stay_radius: float, shell_radius: float) -> float:
    """The left chainstay joint's largest |y - bb.y| (mm), for stay_radius < shell_radius."""
    axis = (rear_axle[0] - bb[0], rear_axle[1] + dropout_spacing / 2 - (bb[1] + spacing / 2),
            rear_axle[2] - bb[2])
    length = math.hypot(*axis)
    if length == 0:
        raise _refuse("The chainstay has zero length, so its joint on the BB shell is not "
                      "defined")
    ux, uy, uz = (c / length for c in axis)
    across = math.hypot(ux, uz)
    if across == 0:
        raise _refuse("The chainstay runs parallel to the BB shell axis, so its joint on the "
                      "shell is not defined")
    # Two unit vectors across the chainstay: `side` is the one nearest +y, `upright` has no y.
    side = (-uy * ux / across, across, -uy * uz / across)
    upright = (-uz / across, 0.0, ux / across)
    # The chainstay starts on the shell's axis. Relative to the BB, each surface line is
    # (nx, spacing/2 + ny, nz) + t * u, t >= 0 toward the dropout, with |(nx, nz)| at most
    # stay_radius < shell_radius. So every line starts inside the shell's cylinder and, not
    # being parallel to its axis, leaves it at the larger root t > 0 of
    # |(nx, nz) + t * (ux, uz)| = shell_radius.
    a = across * across

    def reach(angle: float) -> float:
        """|y - bb.y| where this surface line leaves the shell's cylinder."""
        c, s = math.cos(angle), math.sin(angle)
        nx = stay_radius * (c * upright[0] + s * side[0])
        ny = stay_radius * s * side[1]
        nz = stay_radius * (c * upright[2] + s * side[2])
        half_b = nx * ux + nz * uz
        t = (-half_b + math.sqrt(
            half_b * half_b - a * (nx * nx + nz * nz - shell_radius * shell_radius))) / a
        return abs(spacing / 2 + ny + t * uy)

    step = 2 * math.pi / _ANGLE_SAMPLES
    best = max(range(_ANGLE_SAMPLES), key=lambda k: reach(k * step))
    return max(reach(best * step), _golden_max(reach, (best - 1) * step, (best + 1) * step))


def _golden_max(f, low: float, high: float) -> float:
    """The largest value of `f` on [low, high] by golden-section search."""
    left = high - (high - low) * _INVERSE_GOLDEN
    right = low + (high - low) * _INVERSE_GOLDEN
    f_left, f_right = f(left), f(right)
    while high - low > _ANGLE_TOLERANCE:
        if f_left >= f_right:
            high, right, f_right = right, left, f_left
            left = high - (high - low) * _INVERSE_GOLDEN
            f_left = f(left)
        else:
            low, left, f_left = left, right, f_right
            right = low + (high - low) * _INVERSE_GOLDEN
            f_right = f(right)
    return max(f_left, f_right)
