# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Validation and error reporting (PRD FR-5, FR-15c)."""

import dataclasses
import math

import pytest
from dropout_frames import BASE, STRAIGHT_STAYS, sweep, valid_sweep

from sabcad.bb_joint import INSET_PARAMS
from sabcad.dropouts import (
    DROPOUT_STYLES,
    TANG_TUBES,
    dropout_shape,
    hidden_by,
    outline_segments,
    shape_polygons,
    tube_band,
    tube_end,
)
from sabcad.layouts import LAYOUTS
from sabcad.model import DesignWarning, Frame
from sabcad.params import PARAMS, defaults
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.stay_tops import TipCause, TipUndefined
from sabcad.validate import (
    Problem,
    check,
    dropout_problems,
    length_inputs,
    safe_name,
    segment_distance,
    slot_clearance,
    too_short_for_tang,
    validate,
)
from sabcad.validate import _direction_inputs


def _problems(**overrides):
    values = straight_defaults()
    values.update(overrides)
    frame, problems = check(values)
    assert frame is None
    return problems


def _assert_names(problems, *names):
    assert any(set(p.params) == set(names) and len(p.params) == len(names)
               for p in problems), problems
    assert all(isinstance(p, Problem) and p.message for p in problems)


def test_valid_defaults():
    """FR-5: valid input gives a Frame and no problems (both layouts), for the curved default
    and for the straight design."""
    for base in (defaults(), straight_defaults()):
        for layout in ("diamond", "hellenic"):
            frame, problems = check(dict(base, layout=layout))
            assert problems == []
            assert isinstance(frame, Frame)


def test_non_positive_length():
    """FR-5: non-positive lengths are invalid."""
    _assert_names(_problems(chainstay_length=0), "chainstay_length")


def test_non_positive_diameter():
    """FR-5: non-positive diameters are invalid."""
    _assert_names(_problems(seat_tube_od=0), "seat_tube_od")


def test_wall_too_thick():
    """FR-5: wall >= OD/2 is invalid."""
    _assert_names(_problems(top_tube_od=10, top_tube_wall=5), "top_tube_wall", "top_tube_od")


@pytest.mark.parametrize("angle", [44, 90])
def test_angle_out_of_range(angle):
    """FR-5: angles outside 45-89 degrees are invalid."""
    _assert_names(_problems(head_angle=angle), "head_angle")


def test_no_front_end_solution():
    """FR-5: no real solution in 5.3 step 5 is invalid."""
    _assert_names(_problems(top_tube_length=30), "top_tube_length", "head_tube_length",
                  "seat_tube_length")


def test_bb_drop_not_less_than_chainstay():
    """FR-5: bb_drop >= chainstay_length is invalid."""
    _assert_names(_problems(chainstay_length=150, bb_drop=150), "bb_drop", "chainstay_length")


def test_top_tube_head_offset_outside_tube():
    """FR-5: an offset that places an intersection outside its tube is invalid."""
    _assert_names(_problems(top_tube_head_offset=141), "top_tube_head_offset",
                  "head_tube_length")


def test_seat_stay_offset_below_bb():
    """FR-5: a diamond seat stay offset past the BB is outside the seat tube."""
    _assert_names(_problems(seat_tube_length=300, seat_stay_offset=290), "seat_stay_offset", "seat_tube_length",
                  "seat_tube_extension")


def test_hellenic_offset_outside_top_tube():
    """FR-5: a Hellenic offset longer than the top tube is invalid."""
    _assert_names(_problems(layout="hellenic", top_tube_length=250, hellenic_offset=280),
                  "hellenic_offset",
                  "top_tube_length")


CLEARANCE = ("ss_overlap", "top_tube_od", "ss_spacing_dropout", "hellenic_offset",
             "seat_tube_od", "seat_stay_od")


# The hand values below are for a spacing at the top of 40 (or the default 28.6); FR-5a
# derives it from the overlap on the top tube, s = top_tube_od + seat_stay_od - 2 ss_overlap:
# 40 is overlap 2.3 with 16 mm stays, 11.85 with 35.1 and 11.8 with 35; 28.6 is 13.2 with
# 26.4 and 13.1 with 26.2.
@pytest.mark.parametrize("overrides", [
    {"ss_overlap": 2.3, "hellenic_offset": 10},
    {"ss_overlap": 2.3, "hellenic_offset": 0},
    {"ss_overlap": 11.85, "seat_stay_od": 35.1},
    {"ss_overlap": 13.2, "seat_stay_od": 26.4}])
def test_hellenic_stays_hit_seat_tube(overrides):
    """FR-5: a Hellenic is invalid when the shortest 3D distance between a seat stay's
    center line and the seat tube's (segments, node to node) is less than (seat_tube_od +
    seat_stay_od) / 2, reported against the clearance inputs: the overlap and the top tube's
    OD, which set the spacing at the top (FR-5a), and the rest. Hand values (PRD 5.2
    defaults otherwise, ss_spacing_dropout 141): with spacing 40, hellenic_offset 10 gives
    21.094 mm and 0 gives 20.000 (the stay tops sit on the seat tube axis), both < 22.3,
    and offset 120 gives 31.804 < (28.6 + 35.1) / 2 = 31.85; at spacing 28.6, offset 120
    gives 27.444 < (28.6 + 26.4) / 2 = 27.5."""
    _only(_problems(layout="hellenic", **overrides), *CLEARANCE)


@pytest.mark.parametrize("overrides", [
    {}, {"ss_overlap": 13.1, "seat_stay_od": 26.2}, {"ss_overlap": 2.3, "hellenic_offset": 20},
    {"ss_overlap": 2.3, "hellenic_offset": 30},
    {"ss_overlap": 11.8, "seat_stay_od": 35.0}])
def test_hellenic_stays_clear_seat_tube(overrides):
    """FR-5: Hellenic stays that clear the seat tube are valid. Hand values: the defaults
    (spacing 28.6) give 27.444 mm >= 22.3, and >= (28.6 + 26.2) / 2 = 27.4; with spacing 40,
    offset 20 gives 22.305 and 30 gives 23.458, both >= 22.3, and offset 120 gives 31.804 >=
    (28.6 + 35) / 2 = 31.8."""
    frame, problems = check(dict(straight_defaults(), layout="hellenic", **overrides))
    assert problems == [] and frame is not None


def test_segment_distance():
    """FR-5: the clearance rule's distance is between segments, not infinite lines: hand
    cases for crossing skew segments, parallel segments, and segments whose lines cross
    beyond an end (closest points at the ends)."""
    assert segment_distance((0, 0, 0), (10, 0, 0), (5, -5, 3), (5, 5, 3)) == \
        pytest.approx(3.0)
    assert segment_distance((0, 0, 0), (10, 0, 0), (2, 4, 0), (8, 4, 0)) == \
        pytest.approx(4.0)
    assert segment_distance((0, 0, 0), (10, 0, 0), (13, 4, 0), (13, 10, 0)) == \
        pytest.approx(5.0)
    assert segment_distance((0, 0, 0), (0, 0, 1), (0, 0, 1), (5, 0, 1)) == \
        pytest.approx(0.0)


def test_segment_distance_degenerate():
    """FR-5: a zero-length segment is a point, so the distance is point to segment (or
    point to point), with no division by zero. Hand cases: point (5, 3, 0) to the x-axis
    segment 0..10 is 3; point (13, 4, 0) to it is 5 (nearest the end); two points 3-4-0
    apart are 5 apart; both ways round."""
    seg = ((0, 0, 0), (10, 0, 0))
    assert segment_distance((5, 3, 0), (5, 3, 0), *seg) == pytest.approx(3.0)
    assert segment_distance(*seg, (5, 3, 0), (5, 3, 0)) == pytest.approx(3.0)
    assert segment_distance((13, 4, 0), (13, 4, 0), *seg) == pytest.approx(5.0)
    assert segment_distance(*seg, (13, 4, 0), (13, 4, 0)) == pytest.approx(5.0)
    assert segment_distance((0, 0, 0), (0, 0, 0), (3, 4, 0), (3, 4, 0)) == \
        pytest.approx(5.0)


def test_diamond_ignores_hellenic_only_checks():
    """FR-5: Hellenic-only rules do not apply to a diamond frame: an offset outside the top
    tube, and a hellenic_offset that would put Hellenic stays into the seat tube."""
    values = dict(straight_defaults(), top_tube_length=250, hellenic_offset=280)
    _, problems = check(values)
    assert not any("hellenic_offset" in p.params for p in problems)
    for offset in (280, 10):
        frame, problems = check(dict(straight_defaults(), hellenic_offset=offset))
        assert problems == [] and frame is not None


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_stay_overlap_at_least_1mm(layout):
    """FR-5a: each seat stay overlaps the tube it joins by at least 1 mm, now the
    overlap input's range: 1 is valid, 0.99 is a range problem naming only ss_overlap."""
    frame, problems = check(dict(straight_defaults(), layout=layout, ss_overlap=1.0))
    assert problems == [] and frame is not None
    problems = validate(dict(straight_defaults(), layout=layout, ss_overlap=0.99))
    _only(problems, "ss_overlap")
    assert problems[0].message == "Seat stay overlap must be between 1 and 60 mm (ss_overlap)."


# FR-5: the 1 mm rule's far side. A stay overlapping by more than the tube's OD passes it, so
# its overlap on the far side is tube OD + seat_stay_od - ss_overlap. With the PRD defaults
# (a 28.6 mm receiving tube, 16 mm stays) that is at least 1 mm up to ss_overlap 43.6.
FAR_SIDE = {"diamond": ("seat tube", "seat_tube_od"), "hellenic": ("top tube", "top_tube_od")}
# Crossed that far, a Hellenic's stays pass the seat tube: at the defaults they come 20.7 mm
# from its center line, short of the 22.3 they need (FR-5). A 20 mm seat tube needs 18, and
# its OD does not enter the far-side limit, which a Hellenic takes from the top tube.
FAR_SIDE_FRAME = {"diamond": {}, "hellenic": {"seat_tube_od": 20.0, "hellenic_offset": 0.0}}


# The inputs that set the seat stay's OD at its top, besides seat_stay_od, when it tapers
# (PRD 5.2): a refusal that depends on that OD names them too.
SEAT_STAY_TAPER = ("seat_stay_taper_end", "seat_stay_taper_od", "seat_stay_taper_length")
# "tapered" is the defaults' seat stay; "straight" the same design with it straight.
STAYS = {"tapered": {}, "straight": {"seat_stay_taper_length": 0.0}}


def _far_side_names(receiving: str, stays: str = "tapered") -> tuple:
    """The inputs the far-side refusal names (FR-5)."""
    return ("ss_overlap", receiving, "seat_stay_od",
            *(SEAT_STAY_TAPER if stays == "tapered" else ()))


def _far_side_problem(layout: str, limit: str, stays: str = "tapered") -> Problem:
    """The far-side refusal, its params and text exactly (FR-5)."""
    tube, tube_od = FAR_SIDE[layout]
    names = _far_side_names(tube_od, stays)
    return Problem(names,
                   f"Seat stay overlap must be at most {limit} mm, so each seat stay overlaps "
                   f"the {tube} it joins by at least 1 mm on the tube's far side "
                   f"({', '.join(names)}).")


@pytest.mark.parametrize("stays", STAYS)
@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_stay_overlap_far_side_boundary(layout, stays):
    """FR-5: each seat stay overlaps the tube it joins by at least 1 mm on its far side too.
    With a 28.6 mm receiving tube and 16 mm stays, ss_overlap 43.6 (28.6 + 16 - 1) is valid,
    with only warning (b): the stays cross by 2 x 43.6 - 28.6 = 58.60 mm. 43.61 leaves 0.99
    mm and is refused: one problem naming ss_overlap, the receiving tube's OD and
    seat_stay_od. (FAR_SIDE_FRAME: the Hellenic's stays clear its seat tube.) The default
    seat stay tapers at its dropout end (PRD 5.2), so its OD at the top is the same 16 and
    the limit too; the refusal also names the taper's inputs, which set that OD."""
    tube_od = FAR_SIDE[layout][1]
    values = dict(straight_defaults(), layout=layout, **FAR_SIDE_FRAME[layout], **STAYS[stays])
    frame, problems = check(dict(values, ss_overlap=43.6))
    assert problems == [] and frame is not None
    assert frame.warnings == (DesignWarning(
        ("ss_overlap", tube_od),
        f"The seat stays cross by 58.60 mm at the top (ss_overlap, {tube_od})."),)
    frame, problems = check(dict(values, ss_overlap=43.61))
    assert frame is None
    assert problems == [_far_side_problem(layout, "43.6", stays)]


@pytest.mark.parametrize("stays", STAYS)
@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
@pytest.mark.parametrize("overlap", [50.0, 60.0])
def test_floating_stays_refused(layout, overlap, stays):
    """FR-5: overlaps 50 and 60 at the defaults leave each stay 5.4 and 15.4 mm clear of the
    tube's far side (28.6 + 16 - overlap < 0): refused, with the far-side problem only,
    rather than a valid frame whose stays touch nothing."""
    frame, problems = check(dict(straight_defaults(), layout=layout, ss_overlap=overlap,
                                 **STAYS[stays]))
    assert frame is None
    assert problems == [_far_side_problem(layout, "43.6", stays)]


@pytest.mark.parametrize("stays", STAYS)
def test_far_side_limit_follows_both_diameters(stays):
    """FR-5: the far-side limit is the receiving tube's OD + seat_stay_od - 1, so it moves
    with both diameters: seat tube 31.8 and stays 14 give 31.8 + 14 - 1 = 44.8. So 44.8 is
    valid, and 44.81 is refused, quoting 44.8."""
    sizes = {"seat_tube_od": 31.8, "seat_stay_od": 14.0, **STAYS[stays]}
    frame, problems = check(dict(straight_defaults(), ss_overlap=44.8, **sizes))
    assert problems == [] and frame is not None
    _, problems = check(dict(straight_defaults(), ss_overlap=44.81, **sizes))
    assert problems == [_far_side_problem("diamond", "44.8", stays)]


@pytest.mark.parametrize("layout, other", [("diamond", "top_tube_od"),
                                           ("hellenic", "seat_tube_od")])
def test_stay_tops_use_the_joined_tube(layout, other):
    """FR-5a: only the tube the stays join sets their spacing: the other main tube's OD at
    its minimum (10) leaves the default spacing 28.6 (28.6 + 16 - 2 x 8)."""
    frame, problems = check(dict(straight_defaults(), layout=layout, **{other: 10.0}))
    assert problems == [] and frame is not None
    assert frame.numbers["ss_spacing_top"] == pytest.approx(28.6, abs=1e-9)


def _hand_stay_angle(v: dict) -> float:
    """Degrees between a diamond's left seat stay and its seat tube, by hand from PRD 5.3
    and 5.4 and FR-5a, sharing no code with the solver: the rear axle at
    (-sqrt(chainstay_length^2 - bb_drop^2), bb_drop), the stay top seat_tube_length -
    seat_tube_extension - seat_stay_offset up the seat tube line from the BB, at y = half
    the spacings (at the top seat_tube_od + seat_stay_od - 2 ss_overlap)."""
    sa = math.radians(v["seat_angle"])
    tube = (-math.cos(sa), 0.0, math.sin(sa))
    up = v["seat_tube_length"] - v["seat_tube_extension"] - v["seat_stay_offset"]
    top = (up * tube[0], (v["seat_tube_od"] + v["seat_stay_od"] - 2 * v["ss_overlap"]) / 2,
           up * tube[2])
    axle = (-math.sqrt(v["chainstay_length"] ** 2 - v["bb_drop"] ** 2),
            v["ss_spacing_dropout"] / 2, v["bb_drop"])
    stay = [t - a for t, a in zip(top, axle)]
    cos = abs(sum(s * t for s, t in zip(stay, tube))) / math.hypot(*stay)
    return math.degrees(math.acos(min(1.0, cos)))


# PRD FR-5a: an absurd frame whose seat stay is within 1 degree of parallel to the seat
# tube. At seat angle 45, chainstay 99 and BB drop 70 the rear axle lies (to 0.003 degrees)
# on the seat tube's line, so in side view the stay runs along the tube; the stays' sideways
# spread is closed with the largest tubes (spacing 60 + 30 - 2 = 88 at the top, 96 at the
# dropout, on a 90 mm O.L.D.), and the chainstays need an overhang (-10) to reach the shell.
# The case was tuned at a seat stay offset of 25 (then the default), so it is pinned there.
NEAR_PARALLEL = dict(straight_defaults(), **STRAIGHT_STAYS, seat_stay_offset=25.0, seat_angle=45.0, chainstay_length=99.0, bb_drop=70.0,
                     cs_inset_bb=-10.0, seat_tube_od=60.0, seat_stay_od=30.0, ss_overlap=1.0,
                     rear_old=90.0, cs_spacing_dropout=90.0, ss_spacing_dropout=96.0)
STAY_ANGLE_INPUTS = ("layout", "seat_angle", "chainstay_length", "bb_drop", "seat_stay_offset")


def test_near_parallel_stay_is_a_problem():
    """FR-5a: a seat stay within 1 degree of parallel to the tube it joins has no defined
    miter or tip, so check() reports one problem naming the inputs that set the angles, not
    an exception, and the message carries the names. NEAR_PARALLEL's stay is 0.58 degrees
    off the seat tube by hand."""
    assert _hand_stay_angle(NEAR_PARALLEL) == pytest.approx(0.579, abs=0.001)
    frame, problems = check(NEAR_PARALLEL)
    assert frame is None
    _only(problems, *STAY_ANGLE_INPUTS)
    assert problems[0].message == (
        "The seat stay is within 1 degree of parallel to the tube it joins, so its miter and "
        f"tip are not defined ({', '.join(STAY_ANGLE_INPUTS)}).")


def test_near_parallel_boundary():
    """FR-5a: the limit is 1 degree. Widening the stays' spread at the dropout tilts the same
    stay: 100 mm puts it 0.87 degrees off the seat tube (refused), 102 mm 1.01 degrees
    (a frame, with its tip)."""
    inside = dict(NEAR_PARALLEL, ss_spacing_dropout=100.0)
    outside = dict(NEAR_PARALLEL, ss_spacing_dropout=102.0)
    assert _hand_stay_angle(inside) == pytest.approx(0.868, abs=0.001)
    assert _hand_stay_angle(outside) == pytest.approx(1.013, abs=0.001)
    _only(check(inside)[1], *STAY_ANGLE_INPUTS)
    frame, problems = check(outside)
    assert problems == [] and frame is not None
    assert math.isfinite(frame.numbers["seat_stay_tip"])


# PRD FR-5a: a Hellenic whose seat stay is within 1 degree of parallel to the top tube. Found
# by a random search: the rear axle (chainstay 1656, BB drop 196) lies almost on the top
# tube's line, which a long, low front end (short fork and wheel, head angle 87) and a seat
# angle of 52 lay nearly along the stay; the 60 mm stays close the sideways spread.
HELLENIC_NEAR_PARALLEL = dict(
    straight_defaults(), **STRAIGHT_STAYS, layout="hellenic", seat_stay_od=60.0, ss_overlap=1.0, rear_old=112.0,
    cs_spacing_dropout=118.0, ss_spacing_dropout=118.0, seat_angle=52.0,
    seat_tube_extension=2.0, bb_drop=196.0, chainstay_length=1656.0, top_tube_length=1294.0,
    head_tube_length=151.0, fork_length=556.0, head_angle=87.0, front_wheel_radius=156.0,
    rear_wheel_radius=410.0)
HELLENIC_ANGLE_INPUTS = ("layout", "seat_angle", "seat_tube_length", "seat_tube_extension",
                         "top_tube_length", "chainstay_length", "bb_drop", "hellenic_offset")


def _stub_tip(monkeypatch, effect):
    """Replace the solver's length_to_tip with `effect(**kwargs)`."""
    monkeypatch.setattr("sabcad.solve.length_to_tip", effect)


def test_hellenic_near_parallel_stay_is_a_problem(monkeypatch):
    """FR-5a: on a Hellenic the stays join the top tube, so the stay within 1 degree of
    parallel to it is refused naming the inputs that set the stay's and the top tube's
    angles. HELLENIC_NEAR_PARALLEL reaches it: its stay is 0.73 degrees off the top tube,
    measured from the solved nodes (the tip stubbed, so the frame is built)."""
    frame, problems = check(HELLENIC_NEAR_PARALLEL)
    assert frame is None
    _only(problems, *HELLENIC_ANGLE_INPUTS)
    assert problems[0].message == (
        "The seat stay is within 1 degree of parallel to the tube it joins, so its miter and "
        f"tip are not defined ({', '.join(HELLENIC_ANGLE_INPUTS)}).")
    _stub_tip(monkeypatch, lambda **kw: 0.0)
    frame, problems = check(HELLENIC_NEAR_PARALLEL)
    assert problems == []
    n = frame.nodes
    stay = [e - s for s, e in zip(n["ss_dropout_l"], n["ss_top_l"])]
    tube = [e - s for s, e in zip(n["st_tt"], n["tt_ht"])]
    cos = abs(sum(a * b for a, b in zip(stay, tube))) / math.hypot(*stay) / math.hypot(*tube)
    assert math.degrees(math.acos(cos)) == pytest.approx(0.730, abs=0.001)


# The inputs that place a stay's two ends: as for its angle, plus the spacing at the dropout
# and those that set the derived spacing at the top, receiving tube OD + seat_stay_od - 2
# ss_overlap (FR-5a): the seat tube's OD on a diamond, the top tube's on a Hellenic.
DIAMOND_STAY_ENDS = STAY_ANGLE_INPUTS + ("ss_spacing_dropout", "ss_overlap", "seat_tube_od",
                                         "seat_stay_od")
HELLENIC_STAY_ENDS = HELLENIC_ANGLE_INPUTS + ("ss_spacing_dropout", "ss_overlap",
                                              "top_tube_od", "seat_stay_od")


@pytest.mark.parametrize("layout, cause, names", [
    ("diamond", "NEAR_PARALLEL", STAY_ANGLE_INPUTS),
    ("diamond", "ZERO_LENGTH_AXIS", ("seat_tube_length", "seat_tube_extension")),
    ("diamond", "ZERO_LENGTH_STAY", DIAMOND_STAY_ENDS),
    ("diamond", "VERTICAL_STAY", DIAMOND_STAY_ENDS),
    ("hellenic", "NEAR_PARALLEL", HELLENIC_ANGLE_INPUTS),
    ("hellenic", "ZERO_LENGTH_AXIS", ("top_tube_length",)),
    ("hellenic", "ZERO_LENGTH_STAY", HELLENIC_STAY_ENDS),
    ("hellenic", "VERTICAL_STAY", HELLENIC_STAY_ENDS)])
def test_each_undefined_tip_names_its_inputs(monkeypatch, layout, cause, names):
    """FR-5a, FR-5: every cause of an undefined tip is a problem naming its own inputs:
    near-parallel, those that set the stay's angle to its tube; a zero-length receiving
    axis, those that set that tube's length; a zero-length or vertical stay, those that
    place its two ends (as for its angle, plus the spacing at the dropout and, at the top,
    the overlap, the receiving tube's OD and seat_stay_od, which set the derived spacing
    there). Only near-parallel is reached by real inputs, so the refusal is injected
    here."""
    def refuse(**kwargs):
        raise TipUndefined(TipCause[cause], "The tip is not defined.")

    _stub_tip(monkeypatch, refuse)
    frame, problems = check(dict(straight_defaults(), layout=layout))
    assert frame is None
    assert [p.params for p in problems] == [names]
    assert problems[0].message == f"The tip is not defined ({', '.join(names)})."


def test_other_errors_in_the_tip_are_not_problems(monkeypatch):
    """FR-5, errors never pass silently: only an undefined tip becomes a problem. Any other
    ValueError raised while finding the tip is a fault in the code, not in the design, so
    check() lets it propagate instead of reporting it as a problem."""
    def fault(**kwargs):
        raise ValueError("a fault in the code")

    _stub_tip(monkeypatch, fault)
    with pytest.raises(ValueError, match="a fault in the code") as e:
        check(straight_defaults())
    assert e.type is ValueError


@pytest.mark.parametrize("layout, receiving", [("diamond", "seat_tube_od"),
                                               ("hellenic", "top_tube_od")])
@pytest.mark.parametrize("style", ["capped", "butted"])
@pytest.mark.parametrize("cap_angle", [-30.0, 60.0])
@pytest.mark.parametrize("tube_od", [20.0, 60.0])
@pytest.mark.parametrize("stay_od", [10.0, 30.0])
@pytest.mark.parametrize("overlap", [1.0, 60.0])
def test_stay_top_extremes_never_crash(overlap, stay_od, tube_od, cap_angle, style, layout,
                                       receiving):
    """FR-5a, FR-5: with the overlap, the stay's and the receiving tube's ODs and the cap
    angle at their range ends, both styles and both layouts, check() gives a frame (perhaps
    warned) or problems, never an exception or a NaN. That includes spacings at or below
    zero (overlap 60 on the 60 mm tube), which are only warned (the stays cross). Overlap 60
    on the 20 mm tube leaves each stay less than 1 mm on the tube's far side (20 + 10 - 60
    and 20 + 30 - 60 are negative: the stays float clear), so it is refused with the
    far-side problem, never accepted."""
    values = dict(straight_defaults(), layout=layout, ss_overlap=overlap, seat_stay_od=stay_od,
                  ss_cap_angle=cap_angle, ss_top_style=style, **{receiving: tube_od})
    frame, problems = check(values)
    assert (frame is None) == bool(problems)
    assert all(isinstance(p, Problem) and p.message for p in problems)
    far_side = _far_side_names(receiving)  # the default stay tapers: its inputs are named
    if tube_od + stay_od - overlap < 1:
        assert frame is None and any(p.params == far_side for p in problems), problems
    else:
        assert not any(p.params == far_side for p in problems), problems
    if frame is not None:
        assert all(math.isfinite(x) for x in frame.numbers.values())
        assert frame.numbers["seat_stay_tip"] > 0
        if frame.numbers["ss_spacing_top"] <= stay_od:
            assert any("seat stays" in w.message and "at the top" in w.message
                       for w in frame.warnings)


# PRD 5.4, FR-5: the inputs each chainstay-joint refusal names. An inset out of reach
# depends on the chainstays' splay, set by their length and the BB drop. A chainstay at
# least as wide as the shell involves only the two ODs.
REACH_PARAMS = INSET_PARAMS + ("chainstay_length", "bb_drop")
WIDE_PARAMS = ("chainstay_od", "bb_shell_od")


def test_unreachable_inset_is_a_problem():
    """FR-5, PRD 5.4: an inset no chainstay spacing reaches (30 mm inside the faces with the
    defaults: more than where the chainstays touch) is a problem naming the inset inputs
    and the inputs that set the chainstays' splay, not an exception. The message carries the
    names, so every front end shows them."""
    problems = _problems(cs_inset_bb=30)
    _only(problems, *REACH_PARAMS)
    assert "out of reach" in problems[0].message
    assert problems[0].message.endswith(f"({', '.join(REACH_PARAMS)}).")


def test_wide_chainstay_is_a_problem():
    """FR-5, PRD 5.4: a chainstay at least as wide as the BB shell (40 on the default 38)
    has no defined joint on it: one problem, naming only the chainstay's and the shell's
    ODs, in its message too."""
    problems = _problems(chainstay_od=40)
    _only(problems, *WIDE_PARAMS)
    assert "at least as wide as the BB shell" in problems[0].message
    assert problems[0].message.endswith("(chainstay_od, bb_shell_od).")


@pytest.mark.parametrize("bb_shell_od", [20, 38, 60])
@pytest.mark.parametrize("bb_shell_width", [60, 120])
@pytest.mark.parametrize("chainstay_od", [10, 60])
@pytest.mark.parametrize("cs_inset_bb", [-20, 0, 30])
def test_inset_extremes_never_crash(cs_inset_bb, chainstay_od, bb_shell_width, bb_shell_od):
    """FR-5, PRD 5.4: with the inset, chainstay OD and the shell's width and OD at their
    range ends (the OD also at its default), check() gives a frame or problems naming the
    inputs involved, never an exception or a NaN. Every refusal met is one of the two
    expected kinds: an unreachable inset, naming REACH_PARAMS, or a chainstay too wide,
    naming WIDE_PARAMS. Any other refusal fails."""
    values = dict(straight_defaults(), cs_inset_bb=float(cs_inset_bb), chainstay_od=float(chainstay_od),
                  bb_shell_width=float(bb_shell_width), bb_shell_od=float(bb_shell_od))
    frame, problems = check(values)
    assert (frame is None) == bool(problems)
    if frame is not None:
        assert all(math.isfinite(x) for x in frame.numbers.values())
        assert all(math.isfinite(c) for node in frame.nodes.values() for c in node)
    for p in problems:
        if "out of reach" in p.message:
            assert p.params == REACH_PARAMS, p
        else:
            assert "at least as wide" in p.message, p
            assert p.params == WIDE_PARAMS, p


def test_front_axle_too_close_to_bb():
    """FR-5: front axle not ahead of BB by > front wheel radius."""
    problems = _problems(top_tube_length=40)
    _assert_names(problems, "top_tube_length", "head_tube_length", "head_angle", "fork_length",
                  "fork_rake", "front_wheel_radius")
    assert len(problems) == 1


@pytest.mark.parametrize("name", ["", "_", "///", "  ", "ééé"])
def test_design_name_unusable(name):
    """FR-15c: a name empty or only '_' after sanitizing is invalid; the message states
    the rule: only ASCII letters or digits (and '-', '_') survive in file names ("ééé"
    has letters, but not ASCII ones)."""
    problems = _problems(design_name=name)
    assert [p.params for p in problems] == [("design_name",)]
    assert "ASCII letters or digits" in problems[0].message


def test_design_name_dash_is_usable():
    """FR-15c: "-" survives sanitizing, so a name of only '-' is usable."""
    frame, problems = check(dict(defaults(), design_name="-"))
    assert problems == [] and frame is not None


def test_safe_name():
    """FR-15c: every character but letters, digits, '-' and '_' becomes '_'."""
    assert safe_name("My bike/v2.1-a_b") == "My_bike_v2_1-a_b"
    assert safe_name("///") == "___"


def test_all_problems_collected():
    """FR-5: every problem is reported in one pass."""
    values = dict(straight_defaults(), chainstay_length=0, seat_tube_od=0, head_angle=90)
    frame, problems = check(values)
    assert frame is None and len(problems) == 3
    assert len(validate(values)) == 3


@pytest.mark.parametrize("name,bad", [
    ("seat_angle", float("nan")), ("seat_angle", float("inf")),
    ("seat_angle", True), ("seat_angle", "73"), ("layout", "tandem"), ("layout", 3),
    ("design_name", 5), ("top_tube_length", 5000), ("seat_angle", 10**400),
])
def test_every_parameter_checked_against_its_param(name, bad):
    """FR-5: type, finiteness, range and choices are enforced for every input."""
    problems = _problems(**{name: bad})
    assert [p.params for p in problems] == [(name,)]


def test_dropout_style_must_be_a_choice():
    """FR-5, FR-11: a dropout style that is not one of its choices is refused, naming the
    input and its choices by key (the keys are what a design file holds); every style of
    each end is valid."""
    assert [(p.params, p.message) for p in _problems(rear_dropout="horizontal")] == [
        (("rear_dropout",), "Rear dropout must be one of vertical_hanger, vertical, track, "
                            "plate, cut_to_fit (rear_dropout).")]
    assert [(p.params, p.message) for p in _problems(front_dropout="track")] == [
        (("front_dropout",), "Front dropout must be one of vertical, plate, cut_to_fit "
                            "(front_dropout).")]
    for rear in ("vertical_hanger", "vertical", "track", "plate", "cut_to_fit"):
        for front in ("vertical", "plate", "cut_to_fit"):
            assert validate(dict(defaults(), rear_dropout=rear, front_dropout=front)) == []


def test_missing_parameter():
    """FR-5: a missing input is reported by name, not raised."""
    values = straight_defaults()
    del values["bb_drop"]
    frame, problems = check(values)
    assert frame is None and [p.params for p in problems] == [("bb_drop",)]


def test_defaults_valid():
    """FR-5: the defaults pass validation, curved and straight."""
    assert validate(defaults()) == []
    assert validate(straight_defaults()) == []


@pytest.mark.parametrize("param", [p for p in PARAMS if isinstance(p.default, float)],
                         ids=lambda p: p.name)
def test_every_numeric_param_range_enforced(param):
    """FR-5: just below the minimum and just above the maximum name exactly that param."""
    for bad in (param.minimum - 0.01, param.maximum + 0.01):
        problems = validate(dict(straight_defaults(), **{param.name: bad}))
        assert [p.params for p in problems] == [(param.name,)]


def test_down_tube_head_offset_outside_head_tube():
    """FR-5: a down tube offset beyond the head tube is outside its tube."""
    _assert_names(_problems(down_tube_head_offset=141), "down_tube_head_offset",
                  "head_tube_length")


@pytest.mark.parametrize("name,bad", [("top_tube_wall", 14.3), ("bb_drop", 420),
                                      ("hellenic_offset", 560)])
def test_out_of_range_values_named(name, bad):
    """FR-5: out-of-range values are each reported by parameter name."""
    assert [p.params for p in _problems(**{name: bad})] == [(name,)]


def test_seat_stay_offset_out_of_range_named():
    """FR-5: 2001 is out of range and reported by name."""
    assert [p.params for p in _problems(seat_stay_offset=2001)] == [("seat_stay_offset",)]


def _only(problems, *names):
    """Exactly one problem, naming exactly `names`."""
    assert [set(p.params) for p in problems] == [set(names)], problems
    assert len(problems[0].params) == len(names)


def test_head_tube_joints_crossed():
    """FR-5: top_tube_head_offset + down_tube_head_offset >=
    head_tube_length is invalid (the top tube would join at or below the down tube),
    reported against all three. 50 + 50 on a 100 mm head tube is the boundary."""
    _only(_problems(head_tube_length=100, top_tube_head_offset=50, down_tube_head_offset=50),
          "top_tube_head_offset", "down_tube_head_offset", "head_tube_length")
    _only(_problems(head_tube_length=100, top_tube_head_offset=70, down_tube_head_offset=60),
          "top_tube_head_offset", "down_tube_head_offset", "head_tube_length")


def test_head_tube_joints_just_apart():
    """FR-5: 50 + 49.99 on a 100 mm head tube leaves the joints apart: valid."""
    frame, problems = check(dict(straight_defaults(), head_tube_length=100, top_tube_head_offset=50,
                                 down_tube_head_offset=49.99))
    assert problems == [] and frame is not None


@pytest.mark.parametrize("stay", ["cs_spacing_dropout", "ss_spacing_dropout"])
@pytest.mark.parametrize("spacing", [134.99, 147.01, 60, 200])
def test_stay_end_off_plate(stay, spacing):
    """FR-5, FR-11: a rear stay dropout end (spacing / 2) outside
    its plate, [rear_old / 2, rear_old / 2 + dropout_thickness], is invalid, reported
    against that spacing, rear_old and dropout_thickness. Defaults 135 and 6 give the
    plate 67.5 to 73.5, so the spacing must be 135 to 147."""
    _only(_problems(**{stay: spacing}), stay, "rear_old", "dropout_thickness")


@pytest.mark.parametrize("cs, ss", [(135, 147), (147, 135), (141, 141)])
def test_stay_ends_on_plate(cs, ss):
    """FR-5, FR-11: stay ends on the inner face, the outer face or the mid-plane are
    valid (rear_old 135, dropout_thickness 6)."""
    frame, problems = check(dict(straight_defaults(), cs_spacing_dropout=cs, ss_spacing_dropout=ss))
    assert problems == [] and frame is not None


def test_stay_end_rule_follows_old_and_thickness():
    """FR-5: the plate moves with rear_old and dropout_thickness: rear_old 120 and
    thickness 10 put the plate at 60 to 70, so the default spacing 141 (70.5) is off it
    for both stays, and 140 (70) is on it."""
    problems = _problems(rear_old=120, dropout_thickness=10)
    assert sorted(p.params[0] for p in problems) == ["cs_spacing_dropout",
                                                     "ss_spacing_dropout"]
    frame, problems = check(dict(straight_defaults(), rear_old=120, dropout_thickness=10,
                                 cs_spacing_dropout=140, ss_spacing_dropout=120))
    assert problems == [] and frame is not None


# --- dropout refusals (FR-5, FR-11) -------------------------------------------------------

def _dropout(**overrides):
    values = dict(straight_defaults(), **overrides)
    return [p.message for p in dropout_problems(values, solve(values))]


def _moved_seat_stays(frame, length):
    """`frame` with both seat stay tops moved along their stay to a 3D `length`."""
    nodes = dict(frame.nodes)
    for s in "lr":
        drop, top = nodes[f"ss_dropout_{s}"], nodes[f"ss_top_{s}"]
        k = length / math.dist(drop, top)
        nodes[f"ss_top_{s}"] = tuple(d + k * (t - d) for d, t in zip(drop, top))
    return dataclasses.replace(frame, nodes=nodes)


FORK_F1 = ("The fork blades are 30.99 mm long; the front dropout's 30 mm tang needs more "
           "than 31 mm (front_dropout, fork_length, fork_blade_spacing_crown, front_old, "
           "dropout_thickness).")
CHAINSTAY_F1 = ("The chainstays are 35.85 mm long; the rear dropout's 35 mm tang needs more "
                "than 36 mm (rear_dropout, chainstay_length, cs_inset_bb, chainstay_od, "
                "bb_shell_od, bb_shell_width, cs_spacing_dropout).")
SEAT_STAY_F1 = ("The seat stays are {:.2f} mm long; the rear dropout's 30 mm tang needs more "
                "than 31 mm (rear_dropout, layout, seat_angle, chainstay_length, bb_drop, "
                "seat_stay_offset, seat_tube_length, seat_tube_extension, ss_spacing_dropout, "
                "ss_overlap, seat_tube_od, seat_stay_od).")


def test_f1_fork_blades_at_the_edge():
    """FR-5: a blade not longer than its tang + 1 mm is refused, naming what sets it."""
    assert _dropout(fork_length=25.23, fork_rake=10) == [FORK_F1]
    assert _dropout(fork_length=25.25, fork_rake=10) == []
    assert _dropout(fork_length=25.23, fork_rake=10, front_dropout="plate") == []


def test_f1_chainstays_at_the_edge():
    """FR-5: the chainstay's tang is 35 mm; the edge is 36 mm."""
    assert _dropout(**BASE, chainstay_length=35.6) == [CHAINSTAY_F1]
    assert _dropout(**BASE, chainstay_length=36.0) == []


def test_f1_seat_stays_on_a_moved_frame():
    """FR-5: seat stays on a solved frame with moved tops, on the edge of 31 mm."""
    values = straight_defaults()
    frame = solve(values)
    for length, expected in ((30.90, [SEAT_STAY_F1.format(30.90)]),
                             (31.00, [SEAT_STAY_F1.format(31.00)]), (31.10, [])):
        moved = _moved_seat_stays(frame, length)
        assert [p.message for p in dropout_problems(values, moved)] == expected


F2_CHAINSTAY = ("The rear dropout's axle slot runs into the chainstay: it must clear it by "
                "1.5 mm (rear_dropout, chainstay_length, bb_drop).")


def test_f2_chainstay_at_the_edge():
    """FR-5: the slot must clear the chainstay's band by 1.5 mm. With a straight chainstay
    (the twin) the edge is at BB drop 181 / 182. The default chainstay tapers to 16 at its
    dropout end (PRD 5.2), so its band is narrower there and the edge moves out: 182 clears,
    and the first BB drop that is refused is later, where the clearance (the slot's half
    width + 1.5 mm = SLOT_CLEARANCE) is crossed."""
    straight = dict(STRAIGHT_STAYS)
    assert _dropout(chainstay_length=250, bb_drop=181, **straight) == []
    assert _dropout(chainstay_length=250, bb_drop=182, **straight) == [F2_CHAINSTAY]
    assert _dropout(chainstay_length=250, bb_drop=182, rear_dropout="track", **straight) == []
    assert _dropout(chainstay_length=250, bb_drop=182, rear_dropout="plate", **straight) == []
    assert _dropout(chainstay_length=250, bb_drop=182) == []
    first = next(d for d in range(182, 400) if _dropout(chainstay_length=250, bb_drop=d))
    assert _dropout(chainstay_length=250, bb_drop=first) == [F2_CHAINSTAY]
    assert _dropout(chainstay_length=250, bb_drop=first - 1) == []
    values = dict(straight_defaults(), chainstay_length=250, bb_drop=first)
    threshold = DROPOUT_STYLES[("rear", values["rear_dropout"])].slot_width / 2 + 1.5
    assert slot_clearance(values, solve(values), "chainstay") < threshold
    below = dict(values, bb_drop=first - 1)
    assert slot_clearance(below, solve(below), "chainstay") >= threshold - 1e-6


def test_f2_names_the_layout_inputs_for_seat_stays():
    """FR-5: a Hellenic seat stay across a level slot names the layout and front-end inputs."""
    values = dict(straight_defaults(), layout="hellenic", rear_dropout="track")
    frame = solve(values)
    ax, _, az = frame.nodes["rear_axle"]
    nodes = dict(frame.nodes)
    for s in "lr":
        y = nodes[f"ss_top_{s}"][1]
        nodes[f"ss_top_{s}"] = (ax + 200 * math.sin(math.radians(-80)), y,
                                az - 200 * math.cos(math.radians(-80)))
    moved = dataclasses.replace(frame, nodes=nodes)
    assert [p.message for p in dropout_problems(values, moved)] == [
        "The rear dropout's axle slot runs into the seat stay: it must clear it by 1.5 mm "
        "(rear_dropout, layout, seat_angle, seat_tube_length, seat_tube_extension, "
        "top_tube_length, chainstay_length, bb_drop, hellenic_offset, head_angle, "
        "head_tube_length, top_tube_head_offset, lower_stack, fork_length, fork_rake, "
        "front_wheel_radius, rear_wheel_radius)."]


def test_f2_skipped_after_f1():
    """FR-5: a tube F1 refuses is not also refused by F2 (one problem for it)."""
    messages = _dropout(**dict(BASE, chainstay_length=35.6, bb_drop=34))
    assert len(messages) == 1 and "mm long" in messages[0]
    # Without F1's refusal, the same slot refuses the chainstay (so F2 was skipped, not absent).
    longer = _dropout(**dict(BASE, chainstay_length=36.0, bb_drop=34))
    assert len(longer) == 1 and "axle slot" in longer[0]


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_f1_names_are_the_length_inputs(layout):
    """FR-5: F1 names exactly the inputs that set each tube's length."""
    base = dict(straight_defaults(), layout=layout)
    base_numbers = solve(base).numbers
    number_params = [p for p in PARAMS if p.choices is None and not isinstance(p.default, str)]
    moved = {tube: set() for tube in ("chainstay", "seat_stay", "fork_blade")}
    for param in number_params:
        x = base[param.name]
        step = max(0.02 * abs(x), 0.5)
        new = x + step if x + step <= param.maximum else x - step
        assert param.minimum <= new <= param.maximum, param.name
        numbers = solve(dict(base, **{param.name: new})).numbers
        for tube, names in moved.items():
            key = f"tube_length:{tube}_l"
            if abs(numbers[key] - base_numbers[key]) > 1e-7:
                names.add(param.name)
    for tube, names in moved.items():
        assert names == set(length_inputs(tube, layout)) - {"layout"}, tube


def test_receiving_place_inputs():
    """FR-5a, FR-5: the layout's extra inputs that place the receiving tube."""
    assert LAYOUTS["diamond"].receiving_place_inputs == ()
    assert LAYOUTS["hellenic"].receiving_place_inputs == (
        "head_angle", "head_tube_length", "top_tube_head_offset", "lower_stack", "fork_length",
        "fork_rake", "front_wheel_radius", "rear_wheel_radius")


@pytest.mark.parametrize("stays", STAYS)
def test_tube_band(stays):
    """FR-11: the band is the tube's width, from its start to the far node, in the side
    plane. A straight chainstay's is its OD wide, 4 points; the default chainstay tapers at
    its dropout end (PRD 5.2) over less than its length, so its band is 6 points, the end
    diameter wide from the start and the OD wide at the far node."""
    values = dict(straight_defaults(), **({} if stays == "tapered" else STRAIGHT_STAYS))
    frame = solve(values)
    node = frame.nodes["cs_dropout_l"]
    tang = tube_end(frame, "chainstay_l")
    far = frame.nodes["cs_bb_l"]
    start_od = values["chainstay_taper_od"] if stays == "tapered" else values["chainstay_od"]
    assert values["chainstay_od"] == 22.2 and start_od == (16.0 if stays == "tapered" else 22.2)
    band = tube_band(frame, "chainstay_l", start="tang")
    assert len(band) == (6 if stays == "tapered" else 4)
    # the nearest corner to a band end is half the width there away
    assert min(math.dist(p, (tang[0], tang[2])) for p in band) == pytest.approx(
        start_od / 2, abs=1e-9)
    assert min(math.dist(p, (far[0], far[2])) for p in band) == pytest.approx(
        values["chainstay_od"] / 2, abs=1e-9)
    from_node = tube_band(frame, "chainstay_l", start="node")
    assert min(math.dist(p, (node[0], node[2])) for p in from_node) == pytest.approx(
        start_od / 2)
    with pytest.raises(ValueError):
        tube_band(frame, "chainstay_l", start="middle")


def test_dropout_extremes_never_crash():
    """FR-5, FR-11: over the range ends and every style, check() never raises; each valid
    frame's shapes, outlines and hidden parts come out non-empty."""
    for v in sweep():
        frame, problems = check(v)
        assert (frame is None) == bool(problems)
    valid = valid_sweep()
    assert {(v["rear_dropout"], v["front_dropout"]) for v, _ in valid} >= {
        (r, f) for r in ("vertical_hanger", "vertical", "track", "plate")
        for f in ("vertical", "plate")}
    for v, frame in valid:
        for end, style, old in (("rear", v["rear_dropout"], v["rear_old"]),
                                ("front", v["front_dropout"], v["front_old"])):
            if (end, style) not in DROPOUT_STYLES:
                continue
            for side in "lr":
                shape = dropout_shape(end, style, side, frame, old=old,
                                      thickness=v["dropout_thickness"])
                pieces, cutouts = shape_polygons(shape, 48)
                outline = outline_segments(pieces, cutouts)
                assert pieces and cutouts and outline
                bands = [tube_band(frame, f"{t}_{side}", start="tang")
                         for t in TANG_TUBES[end]]
                assert hidden_by(outline, bands)


def _side_angle(values, tube):
    """The tube's direction in the side plane, from its dropout node to its other node."""
    frame = solve(values)
    t = next(t for t in frame.tubes if t.name == f"{tube}_l")
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    return math.atan2(b[2] - a[2], b[0] - a[0])


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_f2_names_are_the_direction_inputs(layout):
    """FR-5: F2 names exactly the inputs that set each tube's side-plane direction, which is
    what puts the tube across the slot (the band's width and offset only shift the edge)."""
    base = dict(straight_defaults(), layout=layout)
    number_params = [p for p in PARAMS if p.choices is None and not isinstance(p.default, str)]
    for tube in ("chainstay", "seat_stay", "fork_blade"):
        before = _side_angle(base, tube)
        moved = set()
        for param in number_params:
            x = base[param.name]
            step = max(0.02 * abs(x), 0.5)
            new = x + step if x + step <= param.maximum else x - step
            assert param.minimum <= new <= param.maximum, param.name
            if abs(_side_angle(dict(base, **{param.name: new}), tube) - before) > 1e-9:
                moved.add(param.name)
        assert moved == set(_direction_inputs(tube, layout)) - {"layout"}, tube


def test_slot_clearance_follows_the_named_inputs():
    """FR-5: at the chainstay edge, the clearance moves with the inputs F2 names for its
    direction, and is the distance F2 compares with half the slot plus 1.5 mm. A straight
    chainstay's is 6.456 mm at the edge; the default one tapers (PRD 5.2) to a narrower band
    at the tang, so its clearance there is larger, by less than the band's narrowing
    (the OD less the end diameter, over two)."""
    straight = dict(straight_defaults(), chainstay_length=250, bb_drop=182, **STRAIGHT_STAYS)
    assert slot_clearance(straight, solve(straight), "chainstay") == pytest.approx(
        6.456, abs=0.001)
    values = dict(straight, chainstay_taper_length=straight_defaults()["chainstay_taper_length"])
    frame = solve(values)
    clearance = slot_clearance(values, frame, "chainstay")
    narrowing = (values["chainstay_od"] - values["chainstay_taper_od"]) / 2
    assert 6.456 < clearance < 6.456 + narrowing + 0.001
    for name, new in (("bb_drop", 181), ("chainstay_length", 252)):
        other = dict(values, **{name: new})
        assert slot_clearance(other, solve(other), "chainstay") != pytest.approx(
            clearance, abs=1e-6), name


def test_f1_limit_is_tang_plus_one():
    """FR-5: a length of exactly tang + 1 mm is refused; 0.01 mm more is accepted."""
    for tang in (30.0, 35.0):
        assert too_short_for_tang(tang + 1, tang)
        assert too_short_for_tang(tang + 1 - 0.01, tang)
        assert not too_short_for_tang(tang + 1 + 0.01, tang)
