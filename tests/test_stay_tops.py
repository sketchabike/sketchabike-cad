# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Seat stay tops (FR-5a): the stays' center spacing at the top, derived from their overlap
on the tube they join; the two design warnings (butted stays with partial overlap, stays
that meet); and a stay's length to its tip, the cut length a builder needs."""

import math

import pytest

from sabcad.model import DesignWarning
from straight import straight_defaults
from sabcad.stay_tops import (
    TipCause,
    TipUndefined,
    built_cap_angle,
    cap_offset,
    length_to_tip,
    stay_top_warnings,
    top_spacing,
)
from sabcad.validate import check

STAY_OD = 16.0  # PRD default seat_stay_od
TUBE_OD = 28.6  # PRD default seat_tube_od and top_tube_od
RECEIVER = {"diamond": "seat_tube", "hellenic": "top_tube"}  # the tube the stays join


def _frame(overlap: float = 8.0, layout: str = "diamond"):
    """The PRD-default frame with the stays placed for `overlap` (FR-5a)."""
    values = dict(straight_defaults(), layout=layout, ss_overlap=overlap)
    frame, problems = check(values)
    assert problems == []
    return frame


def _stay(frame) -> dict:
    """The left seat stay and its receiving tube, as length_to_tip takes them."""
    n = frame.nodes
    tube = next(t for t in frame.tubes if t.name == RECEIVER[frame.layout])
    return {"dropout_end": n["ss_dropout_l"], "top_node": n["ss_top_l"], "stay_od": STAY_OD,
            "receiving_axis": (n[tube.start], n[tube.end]), "receiving_od": tube.od}


def _tip(frame, style: str = "capped", angle: float = 0.0) -> float:
    return length_to_tip(style=style, cap_angle_deg=angle, **_stay(frame))


def _warnings(style: str, overlap: float, tube: str = "seat_tube",
              stay_od: float = STAY_OD) -> list[DesignWarning]:
    return stay_top_warnings(style=style, overlap=overlap, stay_od=stay_od,
                             receiving_od=TUBE_OD, receiving_tube=tube)


def _partial(overlap: float, tube: str = "seat tube") -> DesignWarning:
    return DesignWarning(("ss_overlap", "ss_top_style", "seat_stay_od"),
                         f"Butted seat stays overlap the {tube} by only {overlap:.2f} mm of "
                         f"their 16.00 mm diameter: their ends are open past it "
                         f"(ss_overlap, ss_top_style, seat_stay_od).")


def _cross(by: str, tube_od: str = "seat_tube_od") -> DesignWarning:
    return DesignWarning(("ss_overlap", tube_od),
                         f"The seat stays cross by {by} mm at the top (ss_overlap, "
                         f"{tube_od}).")


TOUCH = DesignWarning(("ss_overlap", "seat_tube_od"),
                      "The seat stays touch at the top (ss_overlap, seat_tube_od).")


def test_top_spacing():
    """FR-5a: the derived spacing is tube OD + stay OD - 2 overlap. The default overlap, 8,
    reproduces today's spacing, 28.6; overlap 2 gives 40.6, and full overlap (16) 12.6."""
    assert top_spacing(TUBE_OD, STAY_OD, 8.0) == pytest.approx(28.6)
    assert top_spacing(TUBE_OD, STAY_OD, 2.0) == pytest.approx(40.6)
    assert top_spacing(TUBE_OD, STAY_OD, 16.0) == pytest.approx(12.6)


def test_cap_offset():
    """FR-5a, PRD 6.3 (3D conventions): the cap plane through the top node, turned a from
    square, meets the stay's rim (OD/2) tan a along the stay from the node, one corner that
    far past it and the other as far short. 16 mm stays at 30 degrees: 8 tan 30 = 4.618802,
    and -4.618802 at -30; 30 mm stays at 60: 15 tan 60 = 25.980762; 0 at 0. An angle of 90
    or more either way, or no number at all, closes nothing: a ValueError naming
    ss_cap_angle."""
    assert cap_offset(16.0, 30.0) == pytest.approx(4.618802, abs=1e-6)
    assert cap_offset(16.0, -30.0) == pytest.approx(-4.618802, abs=1e-6)
    assert cap_offset(30.0, 60.0) == pytest.approx(25.980762, abs=1e-6)
    assert cap_offset(16.0, 0.0) == 0.0
    for angle in (90.0, -90.0, 120.0, math.nan):
        with pytest.raises(ValueError, match="ss_cap_angle"):
            cap_offset(16.0, angle)


def test_built_cap_angle():
    """FR-5a: the cap angle a top end is built with: the angle when capped, None when butted
    (square at the node, the angle ignored). Any other style is a ValueError naming
    ss_top_style."""
    assert built_cap_angle("capped", 30.0) == 30.0
    assert built_cap_angle("capped", 0.0) == 0.0
    assert built_cap_angle("butted", 30.0) is None
    with pytest.raises(ValueError, match="ss_top_style"):
        built_cap_angle("fastback", 0.0)


def test_warning_a_butted_partial():
    """FR-5a: butted stays with less than full overlap are warned, naming the receiving tube,
    the overlap and the stay diameter. Capped stays, and butted stays at full overlap (the
    overlap equal to the stay diameter), are not warned for it."""
    assert _warnings("butted", 12.0) == [_partial(12.0)]
    assert _warnings("butted", 12.0, "top_tube") == [_partial(12.0, "top tube")]
    assert _warnings("capped", 12.0) == []
    # Full overlap: no warning (a). The stays cross by 3.40 mm, which is warning (b).
    assert _warnings("butted", 16.0) == [_cross("3.40")]


def test_warning_a_counts_either_side():
    """FR-5a: the overlap warning (a) counts is the stay's width inside the tube's width, on
    either side: min(ss_overlap, tube OD + seat_stay_od - ss_overlap, tube OD). On the near
    side it is the overlap itself: 12 quotes 12.00. Past the 28.6 mm tube's far side it is
    28.6 + 16 - 30 = 14.60 at overlap 30: the butted ends are open past the far wall, so (a)
    quotes 14.60, then (b), crossing by 2 x 30 - 28.6 = 31.40. From 16 to 28.6 the whole
    16 mm stay is inside the tube: full overlap, no (a), only (b)."""
    assert _warnings("butted", 12.0) == [_partial(12.0)]
    assert _warnings("butted", 30.0) == [_partial(14.6), _cross("31.40")]
    assert _warnings("butted", 16.0) == [_cross("3.40")]
    assert _warnings("butted", 20.0) == [_cross("11.40")]
    assert _warnings("butted", 28.6) == [_cross("28.60")]


def test_warning_a_stay_wider_than_its_tube():
    """FR-5a: a stay wider than the tube it joins always hangs past it, whatever the
    overlap: 30 mm stays on the 28.6 mm tube at overlap 29.3 have 29.3 on the near side and
    28.6 + 30 - 29.3 = 29.3 on the far side, but only 28.6 mm inside the tube. (a) quotes
    that, 28.60 of their 30.00 mm."""
    assert _warnings("butted", 29.3, stay_od=30.0) == [
        DesignWarning(("ss_overlap", "ss_top_style", "seat_stay_od"),
                      "Butted seat stays overlap the seat tube by only 28.60 mm of their "
                      "30.00 mm diameter: their ends are open past it (ss_overlap, "
                      "ss_top_style, seat_stay_od)."),
        _cross("30.00")]


def test_warning_a_full_overlap_on_the_far_side_is_exact():
    """FR-5a: full overlap is the stay's width inside the tube equal to its diameter. With
    59.66 mm stays on a 59.98 mm tube at overlap 59.98, the far side's 59.98 + 59.66 - 59.98
    is 59.66 (floats give a hair less, 59.65999999999999), so there is no (a): only (b),
    crossing by 2 x 59.98 - 59.98 = 59.98."""
    warnings = stay_top_warnings(style="butted", overlap=59.98, stay_od=59.66,
                                 receiving_od=59.98, receiving_tube="seat_tube")
    assert warnings == [_cross("59.98")]


def test_warning_b_touch_and_cross():
    """FR-5a: stays that meet at the top are warned: they touch when the derived spacing
    equals the stay diameter, and cross by the difference when it is less, including a
    spacing of zero or below. Stays apart are not warned."""
    assert top_spacing(TUBE_OD, STAY_OD, 14.3) == pytest.approx(STAY_OD)
    assert _warnings("capped", 14.3) == [TOUCH]
    assert _warnings("capped", 16.0) == [_cross("3.40")]
    assert _warnings("capped", 8.0) == []
    assert top_spacing(TUBE_OD, STAY_OD, 30.0) == pytest.approx(-15.4)
    assert _warnings("capped", 30.0) == [_cross("31.40")]


def test_crossing_names_the_receiving_tube():
    """FR-5a: the crossing is 2 overlap - the receiving tube's OD; the stays' own diameter
    cancels. So overlap 16 on the 28.6 mm tube crosses by 3.40 whether the stays are 16 or 30
    mm, and warning (b) names the overlap and the receiving tube's OD: seat_tube_od on a
    diamond, top_tube_od on a Hellenic. Half the tube's OD (14.3) is where they touch, for
    either stay diameter."""
    for stay_od in (16.0, 30.0):
        assert _warnings("capped", 16.0, stay_od=stay_od) == [_cross("3.40")]
        assert _warnings("capped", 14.3, stay_od=stay_od) == [TOUCH]
    assert _warnings("capped", 16.0, "top_tube") == [_cross("3.40", "top_tube_od")]
    assert _warnings("capped", 14.3, "top_tube") == [DesignWarning(
        ("ss_overlap", "top_tube_od"),
        "The seat stays touch at the top (ss_overlap, top_tube_od).")]


def test_both_warnings_in_order():
    """FR-5a: butted stays overlapping by 15 (spacing 14.6) are open past the tube and cross
    by 1.40 mm: both warnings, (a) then (b)."""
    assert _warnings("butted", 15.0) == [_partial(15.0), _cross("1.40")]


def test_touch_tolerance_boundary():
    """FR-5a: stays whose crossing is within 1e-9 mm of zero touch. Just past that they
    cross, by 0.00 mm to two places, or are apart and not warned. With zero diameters the
    crossing is exactly twice the overlap, so these boundary values are exact."""
    def meet(crossing: float) -> list[DesignWarning]:
        return stay_top_warnings(style="capped", overlap=crossing / 2, stay_od=0.0,
                                 receiving_od=0.0, receiving_tube="seat_tube")

    assert meet(1e-9) == [TOUCH]
    assert meet(-1e-9) == [TOUCH]
    assert meet(2e-9) == [_cross("0.00")]
    assert meet(-2e-9) == []


def test_unknown_style_refused():
    """FR-5a: the top style is a flat cap or butted; any other style is an error, never
    treated as one of them. Validation refuses it first, so here it is a plain ValueError,
    not TipUndefined: a fault in the caller."""
    with pytest.raises(ValueError, match="ss_top_style") as e:
        _warnings("fastback", 8.0)
    assert e.type is ValueError
    with pytest.raises(ValueError, match="ss_top_style") as e:
        _tip(_frame(), style="fastback")
    assert e.type is ValueError


def test_zero_length_stay_refused():
    """FR-5a: a stay of zero length has no axis to measure along; an error, not a number:
    TipUndefined with its cause."""
    stay = dict(_stay(_frame()), dropout_end=_frame().nodes["ss_top_l"])
    with pytest.raises(TipUndefined, match="zero length") as e:
        length_to_tip(style="capped", cap_angle_deg=0.0, **stay)
    assert e.value.cause is TipCause.ZERO_LENGTH_STAY


def test_cap_angle_of_90_or_more_refused():
    """FR-5a: a cap plane turned 90 degrees or more from square no longer closes the stay
    (it would hold the stay's axis), so a capped stay refuses it. A butted stay ignores the
    cap angle, so it still gives its true length. The input's range (-30 to 60) refuses such
    angles first, so here it is a plain ValueError, not TipUndefined."""
    frame = _frame()
    for angle in (90.0, -90.0, 120.0):
        with pytest.raises(ValueError, match="ss_cap_angle") as e:
            _tip(frame, "capped", angle)
        assert e.type is ValueError
    stay = _stay(frame)
    length = math.dist(stay["dropout_end"], stay["top_node"])
    assert _tip(frame, "butted", 90.0) == pytest.approx(length, abs=1e-9)


def test_length_to_tip_square():
    """FR-5a: at cap angle 0 the end is square at the top node. At the default overlap the
    stay's center line is on the tube's surface, so part of the end's rim is outside the
    tube, and the tip is the stay's true length: 486.4266 on a diamond and 581.2686 on a
    Hellenic (the top tube receives). A butted end is square at the node whatever the cap
    angle."""
    frame = _frame()
    stay = _stay(frame)
    length = math.dist(stay["dropout_end"], stay["top_node"])
    assert _tip(frame) == pytest.approx(486.4266, abs=0.01)
    assert _tip(frame) == pytest.approx(length, abs=1e-9)
    for angle in (-30.0, 0.0, 45.0, 60.0):
        assert _tip(frame, "butted", angle) == pytest.approx(length, abs=1e-9), angle
    assert _tip(_frame(layout="hellenic")) == pytest.approx(581.2686, abs=0.01)


def test_length_to_tip_tilted():
    """FR-5a: with overlap 2 the tilted cap's far edge is clear of the tube at +-30 degrees,
    so the tip is L + 8 tan 30 = 490.3887 (L 485.7699), exactly, either way."""
    frame = _frame(2.0)
    stay = _stay(frame)
    exact = math.dist(stay["dropout_end"], stay["top_node"]) + 8 * math.tan(math.radians(30))
    for angle in (-30.0, 30.0):
        assert _tip(frame, "capped", angle) == pytest.approx(490.3887, abs=0.01), angle
        assert _tip(frame, "capped", angle) == pytest.approx(exact, abs=1e-9), angle


# --- An independent oracle: no code shared with sabcad.stay_tops ---

def _o_sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _o_add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _o_mul(a, k):
    return tuple(x * k for x in a)


def _o_dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _o_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _o_unit(a):
    return _o_mul(a, 1 / math.sqrt(_o_dot(a, a)))


def _o_rotate(v, axis, angle):
    """`v` turned by `angle` (rad) about `axis`, right-handed (Rodrigues)."""
    k = _o_unit(axis)
    c, s = math.cos(angle), math.sin(angle)
    return _o_add(_o_add(_o_mul(v, c), _o_mul(_o_cross(k, v), s)),
                  _o_mul(k, _o_dot(k, v) * (1 - c)))


def _oracle_tip(dropout_end, top_node, stay_od, style, cap_angle_deg, receiving_axis,
                receiving_od) -> float:
    """The stay's farthest surviving point along its axis from `dropout_end`, by sampling
    the end of a round bar of `stay_od`. Its end plane passes through `top_node`: square to
    the stay when butted; when capped, its normal is the stay's axis turned by the cap angle
    about (axis x up), which tilts it toward level for a positive angle. Material inside the
    receiving tube's outer cylinder, unbounded along its axis, is removed.

    Sampled: the bar's surface lines, each from the end plane down to where it leaves the
    receiving cylinder (stepped, then halved); around the circle, a coarse sweep zoomed in at
    each peak; and a grid over the end face."""
    start, end = receiving_axis
    along = _o_unit(_o_sub(end, start))
    radius, bar = receiving_od / 2, stay_od / 2
    u = _o_unit(_o_sub(top_node, dropout_end))
    normal = u
    if style == "capped":
        normal = _o_rotate(u, _o_cross(u, (0.0, 0.0, 1.0)), math.radians(cap_angle_deg))
    e1 = _o_unit(_o_cross(u, (1.0, 0.0, 0.0)))
    e2 = _o_cross(u, e1)

    def kept(p) -> bool:
        v = _o_sub(p, start)
        return _o_dot(v, v) - _o_dot(v, along) ** 2 >= radius * radius

    def point(q, t):
        return _o_add(_o_add(dropout_end, q), _o_mul(u, t))

    def end_t(q) -> float:
        """Where the line dropout_end + q + t u meets the end plane."""
        return _o_dot(normal, _o_sub(_o_sub(top_node, dropout_end), q)) / _o_dot(normal, u)

    def farthest(phi: float) -> float:
        q = _o_add(_o_mul(e1, bar * math.cos(phi)), _o_mul(e2, bar * math.sin(phi)))
        t = end_t(q)
        if kept(point(q, t)):
            return t
        inside = t
        while not kept(point(q, t)):
            inside, t = t, t - 1.0
            if t < 0:
                return -math.inf
        outside = t
        for _ in range(60):
            middle = (inside + outside) / 2
            if kept(point(q, middle)):
                outside = middle
            else:
                inside = middle
        return outside

    count = 720
    step = 2 * math.pi / count
    sweep = [farthest(k * step) for k in range(count)]
    best = max(sweep)
    peaks = [k for k in range(count) if sweep[k] > sweep[k - 1]
             and sweep[k] >= sweep[(k + 1) % count]]
    for k in peaks:
        low, high = (k - 1) * step, (k + 1) * step
        for _ in range(5):
            grid = [low + (high - low) * j / 40 for j in range(41)]
            values = [farthest(phi) for phi in grid]
            j = max(range(41), key=values.__getitem__)
            best = max(best, values[j])
            low, high = grid[max(j - 1, 0)], grid[min(j + 1, 40)]
    for i in range(1, 41):
        for k in range(0, count, 2):
            phi = k * step
            q = _o_add(_o_mul(e1, bar * i / 40 * math.cos(phi)),
                       _o_mul(e2, bar * i / 40 * math.sin(phi)))
            t = end_t(q)
            if kept(point(q, t)):
                best = max(best, t)
    return best


# Overlaps 2 and 8 keep the end's far edge clear of the tube at every angle here, so the tip
# is exact: L + 8 tan|a| (L when butted, which ignores the angle). At overlaps 12 and 16, the
# tilted cap's far edge at -30 and 45 degrees is inside the tube, so the tip is set by the
# miter and the cap edge; butted at 16 (full overlap) puts the whole end inside the tube, so
# the tip is on the miter alone. Those need the search's refinement: they are checked to
# 1e-6, the clear cases to 1e-4.
CLEAR = [("capped", angle, overlap) for overlap in (2.0, 8.0)
         for angle in (-30.0, 0.0, 45.0, 60.0)] + [("butted", 45.0, 8.0)]
EDGE_INSIDE = [("capped", angle, overlap) for overlap in (12.0, 16.0)
               for angle in (-30.0, 45.0)] + [("butted", 45.0, 16.0)]


def _clear_edge(stay: dict, style: str, angle: float) -> float:
    """The tip if the end's far edge is clear of the tube: L + (OD/2) tan|a|, or L butted."""
    slope = math.tan(math.radians(abs(angle))) if style == "capped" else 0.0
    return math.dist(stay["dropout_end"], stay["top_node"]) + stay["stay_od"] / 2 * slope


@pytest.mark.parametrize("style, angle, overlap", CLEAR + EDGE_INSIDE)
def test_length_to_tip_independent(style, angle, overlap):
    """FR-5a: the length to tip, the dropout end to the farthest point of the top end's
    material, cap or miter, agrees with an independent sampling of the end: to 1e-6 mm where
    the far edge is inside the tube, and they fall short of the clear-edge value; to 1e-4
    elsewhere, where the tip is the clear-edge value exactly."""
    stay = _stay(_frame(overlap))
    tip = length_to_tip(style=style, cap_angle_deg=angle, **stay)
    oracle = _oracle_tip(style=style, cap_angle_deg=angle, **stay)
    if (style, angle, overlap) in EDGE_INSIDE:
        assert tip == pytest.approx(oracle, abs=1e-6)
        assert tip < _clear_edge(stay, style, angle) - 0.01
    else:
        assert tip == pytest.approx(oracle, abs=1e-4)
        assert tip == pytest.approx(_clear_edge(stay, style, angle), abs=1e-9)


def _tube_in_side_view(beta: float, offset: float, receiving_od: float) -> dict:
    """A stay built directly, not from a frame, and a receiving tube whose axis is turned
    `beta` degrees from the stay's in the stay's side-view plane (toward +z), passing
    `offset` mm to the stay's side of its top node: the stay overlaps that tube by
    receiving_od/2 + 8 - offset at its top node."""
    dropout_end, top_node = (0.0, 60.0, 0.0), (275.0, 14.0, 400.0)
    u = _o_unit(_o_sub(top_node, dropout_end))
    up = _o_unit(_o_sub((0.0, 0.0, 1.0), _o_mul(u, u[2])))
    direction = _o_rotate(u, _o_cross(u, (0.0, 0.0, 1.0)), math.radians(beta))
    through = _o_add(top_node, _o_mul(_o_cross(u, up), offset))
    axis = (_o_sub(through, _o_mul(direction, 100.0)), _o_add(through, _o_mul(direction, 100.0)))
    return {"dropout_end": dropout_end, "top_node": top_node, "stay_od": STAY_OD,
            "receiving_axis": axis, "receiving_od": receiving_od}


def test_length_to_tip_oblique_tube():
    """FR-5a: the length to tip holds for a receiving tube far from square to the stay: its
    axis at 30 degrees to the stay's in the side-view plane, overlap 12 at the top node,
    capped at -30. The tilted cap's far edge is inside the tube, and the tip agrees with the
    independent sampling to 1e-6 mm."""
    stay = _tube_in_side_view(30.0, TUBE_OD / 2 + 8 - 12, TUBE_OD)
    tip = length_to_tip(style="capped", cap_angle_deg=-30.0, **stay)
    assert tip == pytest.approx(_oracle_tip(style="capped", cap_angle_deg=-30.0, **stay),
                                abs=1e-6)
    assert tip < _clear_edge(stay, "capped", -30.0) - 0.01


def test_geometry_without_a_tip_refused():
    """FR-5a: geometry with no defined tip is an error, not a number: a vertical stay (no
    side-view plane to tilt the cap in), a receiving axis of zero length, and a stay
    parallel to the receiving axis (no defined miter). Each is TipUndefined with its cause,
    so the caller can name the inputs involved."""
    vertical = dict(_stay(_frame()), dropout_end=(0.0, 14.3, 0.0), top_node=(0.0, 14.3, 500.0),
                    receiving_axis=((-100.0, 0.0, 480.0), (100.0, 0.0, 480.0)))
    with pytest.raises(TipUndefined, match="vertical") as e:
        length_to_tip(style="capped", cap_angle_deg=0.0, **vertical)
    assert e.value.cause is TipCause.VERTICAL_STAY
    point = _frame().nodes["bb"]
    with pytest.raises(TipUndefined, match="axis has zero length") as e:
        length_to_tip(style="capped", cap_angle_deg=0.0,
                      **dict(_stay(_frame()), receiving_axis=(point, point)))
    assert e.value.cause is TipCause.ZERO_LENGTH_AXIS
    with pytest.raises(TipUndefined, match="parallel") as e:
        length_to_tip(style="capped", cap_angle_deg=0.0, **_tube_in_side_view(0.0, 0.0, 18.0))
    assert e.value.cause is TipCause.NEAR_PARALLEL


def test_near_parallel_stay_refused():
    """FR-5a: a stay within 1 degree of parallel to the tube it joins has no defined miter or
    tip and is refused: at 0.9 degrees. At 1.1 degrees the tip is computed, and agrees with
    the independent sampling to 1e-6 mm. The axes cross at the top node, so the stay's end is
    inside the tube and the tip is on the miter, far down the stay."""
    with pytest.raises(TipUndefined, match="within 1 degree of parallel") as e:
        length_to_tip(style="capped", cap_angle_deg=0.0, **_tube_in_side_view(0.9, 0.0, 18.0))
    assert e.value.cause is TipCause.NEAR_PARALLEL
    stay = _tube_in_side_view(1.1, 0.0, 18.0)
    tip = length_to_tip(style="capped", cap_angle_deg=0.0, **stay)
    assert tip == pytest.approx(_oracle_tip(style="capped", cap_angle_deg=0.0, **stay),
                                abs=1e-6)
    assert tip < _clear_edge(stay, "capped", 0.0) - 10
