# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Seat stay tops (FR-5a): the stays' centre spacing at the top, derived from their overlap
on the tube they join; the two design warnings; and a stay's length to its tip.

Geometry (PRD 5.1, 3D conventions): x forward, y left, z up; mm. A seat stay is a round bar
of its OD on its centre line, from its dropout end to its top node. Its top end is
- capped: cut by the cap plane through the top node. At cap angle 0 the plane is square to
  the stay; the angle turns it in the stay's side-view plane (the plane holding the stay's
  axis and the vertical), toward level when positive. The body reaches past the node as far
  as the plane needs;
- butted: square at the top node, whatever the cap angle.

Either way it is mitred: the material inside the receiving tube's outer cylinder (unbounded
along its axis, as the 3D model's lengthened cutter) is removed.

The length to tip is the largest distance along the stay's axis, from its dropout end, of
the material left: the cut length a builder needs before mitring. The farthest point lies on
the stay's outer surface. (Across the stay, at any distance along it, the section left is a
convex section, less the receiving cylinder's convex section. If any of it is left, some of
its boundary is too: so neither the bore nor the cap face's interior holds the farthest
point.) Each straight line of the outer surface keeps everything up to its end, at the cap
or square plane, less the one stretch inside the receiving cylinder. So its farthest
material is its end, unless that end is inside the cylinder, when it is where the line
enters the cylinder.

Around the stay that gives a function of the surface line's angle. Its largest value is
found among: samples at every half degree; the end's rim at its farthest point, which is
exact; the rim's crossings of the receiving cylinder, by bisection; and the peaks of the
mitre's edge, by golden-section search. Each is a point of material left, so the largest is
the tip. The crossings and peaks are found to 1e-12 rad, which is well within 1e-4 mm.
"""

import math
from enum import Enum

from .model import DesignWarning, Vec3

STYLES = ("capped", "butted")
TOUCH_TOLERANCE = 1e-9  # mm: stays whose crossing is within this of zero touch
# mm: an overlap within this of the stay diameter is full (float noise: inputs have two
# decimals, so a real shortfall is at least 0.01).
FULL_TOLERANCE = 1e-9
# Degrees: a stay closer than this to parallel to the tube it joins has no defined mitre or
# tip (FR-5a), and is refused.
PARALLEL_LIMIT_DEG = 1.0

_ANGLE_SAMPLES = 720  # surface lines sampled around the stay before refining
_ANGLE_TOLERANCE = 1e-12  # rad: bisection and golden-section search stop at this width
_INVERSE_GOLDEN = (math.sqrt(5) - 1) / 2


class TipCause(Enum):
    """Why a stay's geometry has no defined tip (FR-5a)."""

    ZERO_LENGTH_STAY = "zero-length stay"
    VERTICAL_STAY = "vertical stay"
    ZERO_LENGTH_AXIS = "zero-length receiving axis"
    NEAR_PARALLEL = "near-parallel"


class TipUndefined(ValueError):
    """The stay's geometry has no defined tip (FR-5a); `cause` is a TipCause. Its inputs are
    the caller's to name."""

    def __init__(self, cause: TipCause, message: str):
        super().__init__(message)
        self.cause = cause


def top_spacing(receiving_od: float, stay_od: float, overlap: float) -> float:
    """The stays' centre spacing at the top (mm): receiving tube OD + stay OD - 2 overlap.
    Zero or below when the stays reach the centre line or pass it; returned as it is."""
    return receiving_od + stay_od - 2 * overlap


def built_cap_angle(style: str, cap_angle_deg: float) -> float | None:
    """The cap angle (degrees) the stay's top end is built with (FR-5a): `cap_angle_deg`
    when capped, None when butted (square at the node, the angle ignored). Raises
    ValueError for a style not in STYLES."""
    _check_style(style)
    return cap_angle_deg if style == "capped" else None


def cap_offset(stay_od: float, cap_angle_deg: float) -> float:
    """How far (mm) along the stay the cap plane through the top node meets the stay's rim
    at its two corners in the side-view plane: (OD/2) tan(angle). Turned by a positive angle
    the plane reaches this far past the node at the lower corner (-up) and stops this far
    short of it at the upper one; a negative angle gives the negative, and 0 a square end.
    Raises ValueError for an angle of 90 degrees or more either way, or one that is not a
    number: the plane then closes nothing."""
    if not abs(cap_angle_deg) < 90:
        raise ValueError(f"A seat stay cap angle of {cap_angle_deg:g} degrees does not close "
                         f"the stay; it must be less than 90 either way (ss_cap_angle).")
    return stay_od / 2 * math.tan(math.radians(cap_angle_deg))


def cap_normal(leg: Vec3, cap_angle_deg: float) -> Vec3:
    """The unit normal of a stay's cap plane, pointing into the stay: `leg`, the unit
    direction of the stay's end leg at the top node (the chord's when straight, FR-5a),
    turned by the cap angle in the vertical plane holding the leg, toward level when
    positive. A butted top is square to the leg: the normal with angle 0. Raises ValueError
    for a vertical leg and an angle other than 0: the vertical plane is not defined."""
    if cap_angle_deg == 0:
        return leg
    # `down`: perpendicular to the leg, in its vertical plane, pointing down.
    down = _unit(_sub(_scale(leg, leg[2]), (0.0, 0.0, 1.0)), TipCause.VERTICAL_STAY,
                 "The seat stay is vertical, so its cap plane's tilt is not defined")
    a = math.radians(cap_angle_deg)
    return _add(_scale(down, math.sin(a)), _scale(leg, math.cos(a)))


def stay_top_warnings(*, style: str, overlap: float, stay_od: float, receiving_od: float,
                      receiving_tube: str) -> list[DesignWarning]:
    """What is warned, not refused (FR-5a), in this order, for stays joining the tube
    `receiving_tube` ("seat_tube" or "top_tube", whose OD is `receiving_od`):
    (a) butted stays with less than full overlap: their ends are open past the tube. The
        overlap counted is the stay's width inside the tube's width, on either side:
        min(overlap, receiving_od + stay_od - overlap, receiving_od). Past the tube's far
        side the stay hangs out there; a stay wider than the tube hangs out either way.
        Full overlap is that equal to the stay diameter, within FULL_TOLERANCE;
    (b) stays that meet at the top: they touch when the derived spacing equals the stay
        diameter, and cross by the difference when it is less, even at zero or below. The
        crossing is 2 overlap - receiving_od: the stay diameter cancels, so (b) names the
        overlap and the receiving tube's OD.
    Raises ValueError for a style not in STYLES."""
    _check_style(style)
    tube_od = f"{receiving_tube}_od"
    warnings = []
    inside = min(overlap, receiving_od + stay_od - overlap, receiving_od)
    if style == "butted" and inside < stay_od - FULL_TOLERANCE:
        warnings.append(DesignWarning(
            ("ss_overlap", "ss_top_style", "seat_stay_od"),
            f"Butted seat stays overlap the {receiving_tube.replace('_', ' ')} by only "
            f"{inside:.2f} mm of their {stay_od:.2f} mm diameter: their ends are open past "
            f"it (ss_overlap, ss_top_style, seat_stay_od)."))
    crossing = stay_od - top_spacing(receiving_od, stay_od, overlap)
    if abs(crossing) <= TOUCH_TOLERANCE:
        warnings.append(DesignWarning(
            ("ss_overlap", tube_od),
            f"The seat stays touch at the top (ss_overlap, {tube_od})."))
    elif crossing > 0:
        warnings.append(DesignWarning(
            ("ss_overlap", tube_od),
            f"The seat stays cross by {crossing:.2f} mm at the top (ss_overlap, "
            f"{tube_od})."))
    return warnings


def length_to_tip(*, dropout_end: Vec3, top_node: Vec3, stay_od: float, style: str,
                  cap_angle_deg: float, receiving_axis: tuple[Vec3, Vec3],
                  receiving_od: float) -> float:
    """The stay's length to its tip (mm, to 1e-4): along its axis, from `dropout_end` to the
    farthest point of the material left at its top end (module docstring). `receiving_axis`
    is two points on the receiving tube's axis. The cap angle (degrees) is ignored when
    butted.

    Raises ValueError for inputs validation refuses first, a style not in STYLES and a
    capped stay's cap angle that closes nothing (cap_offset). Raises TipUndefined, with its
    TipCause, for geometry with no defined tip: a stay of zero length, a vertical stay (no
    side-view plane), a receiving axis of zero length, or a stay within PARALLEL_LIMIT_DEG
    of parallel to it."""
    cap = built_cap_angle(style, cap_angle_deg)
    shift = 0.0 if cap is None else cap_offset(stay_od, cap)
    length = math.dist(dropout_end, top_node)
    axis = _unit(_sub(top_node, dropout_end), TipCause.ZERO_LENGTH_STAY,
                 "The seat stay has zero length")
    # Across the stay: `up` in its side-view plane, toward +z; `side` square to that plane.
    up = _unit(_sub((0.0, 0.0, 1.0), _scale(axis, axis[2])), TipCause.VERTICAL_STAY,
               "The seat stay is vertical, so its side-view plane is not defined")
    side = _cross(axis, up)
    bar = stay_od / 2
    start, end = receiving_axis
    along = _unit(_sub(end, start), TipCause.ZERO_LENGTH_AXIS,
                  "The receiving tube's axis has zero length")

    def across(v: Vec3) -> Vec3:
        """v less its part along the receiving axis."""
        return _sub(v, _scale(along, _dot(v, along)))

    # A surface line is dropout_end + offset + t * axis, 0 <= t up to its end. It is inside
    # the receiving cylinder where |across(dropout_end + offset - start) + t * axis_across|
    # < receiving_od / 2: between the roots of a quadratic in t. Its leading coefficient `a`
    # is the square of the sine of the angle between the stay and the receiving axis.
    axis_across = across(axis)
    a = _dot(axis_across, axis_across)
    if a < math.sin(math.radians(PARALLEL_LIMIT_DEG)) ** 2:
        raise TipUndefined(TipCause.NEAR_PARALLEL,
                           f"The seat stay is within {PARALLEL_LIMIT_DEG:g} degree of parallel "
                           f"to the tube it joins, so its mitre and tip are not defined.")
    from_axis = across(_sub(dropout_end, start))
    radius_squared = (receiving_od / 2) ** 2

    def surface_line(angle: float) -> tuple[float, bool, float]:
        """For the line at `angle` (0 at `up`, pi/2 at `side`): its end's t on the cap or
        square plane, whether that end is inside the receiving cylinder, and the t where the
        line enters it (-inf when it never does)."""
        c, s = math.cos(angle), math.sin(angle)
        tip = length - shift * c
        offset = across(_add(_scale(up, bar * c), _scale(side, bar * s)))
        rel = _add(from_axis, offset)
        half_b = _dot(rel, axis_across)
        disc = half_b * half_b - a * (_dot(rel, rel) - radius_squared)
        if disc <= 0:
            return tip, False, -math.inf
        root = math.sqrt(disc)
        entry, leave = (-half_b - root) / a, (-half_b + root) / a
        return tip, entry < tip < leave, entry

    def reach(angle: float) -> float:
        """The farthest material on the line at `angle`."""
        tip, inside, entry = surface_line(angle)
        return entry if inside else tip

    def mitre(angle: float) -> float:
        """Where the line at `angle` enters the cylinder, if its end is inside; else -inf."""
        _, inside, entry = surface_line(angle)
        return entry if inside else -math.inf

    step = 2 * math.pi / _ANGLE_SAMPLES
    angles = [k * step for k in range(_ANGLE_SAMPLES)]
    inside = [surface_line(angle)[1] for angle in angles]
    mitres = [mitre(angle) for angle in angles]
    # The rim's farthest point is at -up for a positive cap angle, at up for a negative one,
    # and anywhere on a square end.
    found = [reach(angle) for angle in angles] + [reach(math.pi if shift > 0 else 0.0)]
    for k in range(_ANGLE_SAMPLES):
        after = (k + 1) % _ANGLE_SAMPLES
        if inside[k] != inside[after]:  # the rim crosses the cylinder: its end there
            low, high = angles[k], angles[k] + step
            while high - low > _ANGLE_TOLERANCE:
                middle = (low + high) / 2
                if surface_line(middle)[1] == inside[k]:
                    low = middle
                else:
                    high = middle
            found += [reach(low), reach(high)]
        if mitres[k] > -math.inf and mitres[k] >= max(mitres[k - 1], mitres[after]):
            found.append(reach(_golden_argmax(mitre, angles[k] - step, angles[k] + step)))
    return max(found)


def _check_style(style: str) -> None:
    if style not in STYLES:
        raise ValueError(f"Unknown seat stay top style {style!r}; expected one of "
                         f"{', '.join(STYLES)} (ss_top_style).")


def _golden_argmax(f, low: float, high: float) -> float:
    """Where `f` is largest on [low, high], by golden-section search."""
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
    return left if f_left >= f_right else right


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec3, cause: TipCause, refusal: str) -> Vec3:
    """`a` scaled to length 1; TipUndefined(cause, refusal) when it has (next to) no
    length."""
    size = math.sqrt(_dot(a, a))
    if size < 1e-9:
        raise TipUndefined(cause, f"{refusal}.")
    return _scale(a, 1 / size)
