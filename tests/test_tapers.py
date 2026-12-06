# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Tube tapers: parameters, profile, format 5 migration and refusals (PRD 5.2, FR-5, FR-13)."""

import json
import math

import pytest

from sabcad import design_io, params, tapers
from sabcad.dropouts import tube_end
from sabcad.model import Tube
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.validate import check, validate

# tube -> (label, ((choice, label), (choice, label))), the default end first (PRD 5.2).
EXPECTED = {
    "top_tube": ("Top tube", (("head", "Head end"), ("seat", "Seat end"))),
    "down_tube": ("Down tube", (("bb", "BB end"), ("head", "Head end"))),
    "seat_tube": ("Seat tube", (("bb", "BB end"), ("top", "Top end"))),
    "chainstay": ("Chainstay", (("dropout", "Dropout end"), ("bb", "BB end"))),
    "seat_stay": ("Seat stay", (("dropout", "Dropout end"), ("top", "Top end"))),
    "fork_blade": ("Fork blade", (("dropout", "Dropout end"), ("crown", "Crown end"))),
    "steerer": ("Steerer", (("crown", "Crown end"), ("top", "Top end"))),
    "head_tube": ("Head tube", (("bottom", "Bottom end"), ("top", "Top end"))),
}

# The solved numbers of a version-4 design today (before tapers existed), per layout.
V4_NUMBERS = {
    "diamond": {"stack": 549.9334874861313, "reach": 390.7570120728645,
                "wheelbase": 1008.1382399465529, "seat_stay_tip": 488.30697644160813,
                "tube_length:seat_stay_l": 488.30697644160813,
                "tube_length:chainstay_l": 423.0206623059569,
                "cs_spacing_bb": 40.07466645543538},
    "hellenic": {"stack": 549.9334874861313, "reach": 390.7570120728645,
                 "wheelbase": 1008.1382399465529, "seat_stay_tip": 581.2685518836711,
                 "tube_length:seat_stay_l": 581.2685518836711,
                 "tube_length:chainstay_l": 423.0206623059569,
                 "cs_spacing_bb": 40.07466645543538},
}


def _tube(od, taper_od, length, offset=0.0, node="n"):
    return Tube("t", "a", "b", od, 1.0, taper_node=node, taper_od=taper_od,
                taper_length=length, taper_offset=offset)


def test_profile_linear_then_constant():
    """PRD 5.2: OD(s) runs linearly from taper_od to od over taper_length, then is od."""
    t = _tube(16.0, 12.5, 300.0)
    assert [tapers.od_at(t, d) for d in (0, 150, 300, 400)] == [12.5, 14.25, 16.0, 16.0]


def test_flare():
    """PRD 5.2: taper_od above od is a flare, by the same profile."""
    t = _tube(44.0, 56.0, 100.0)
    assert tapers.od_at(t, 0) == 56.0
    assert tapers.od_at(t, 50) == 50.0


def test_straight_when_length_zero_or_equal_od():
    """PRD 5.2: a tube is straight when taper_length is 0 or taper_od equals od."""
    for length, taper_od in ((0.0, 12.5), (300.0, 16.0)):
        t = _tube(16.0, taper_od, length)
        assert tapers.od_at(t, 0) == 16.0 and tapers.od_at(t, 100) == 16.0
    d = dict(straight_defaults(), chainstay_taper_length=0.0)  # the chainstay tapers by default
    frame = solve(dict(d, seat_stay_taper_od=d["seat_stay_od"]))  # taper_od == od
    assert all(t.taper_node is None for t in frame.tubes)
    frame = solve(dict(d, seat_stay_taper_length=0.0))  # length 0
    assert all(t.taper_node is None for t in frame.tubes)


def test_offset_measured_from_tang():
    """PRD 5.2: a stay tapering at its dropout end tapers from where it physically ends
    (the tang end), so its end there has exactly taper_od."""
    frame = solve(dict(straight_defaults(), seat_stay_taper_od=12.5, seat_stay_taper_length=300.0))
    t = next(t for t in frame.tubes if t.name == "seat_stay_l")
    assert t.taper_node == "ss_dropout_l"
    assert t.taper_offset == math.dist(frame.nodes["ss_dropout_l"],
                                       tube_end(frame, "seat_stay_l"))
    assert t.taper_offset > 0
    assert tapers.od_at_node(frame, t, "ss_dropout_l") == 12.5
    assert tapers.od_at_node(frame, t, "ss_top_l") == 16.0
    assert tapers.physical_length(frame, t) == math.dist(tube_end(frame, "seat_stay_l"),
                                                         frame.nodes["ss_top_l"])


def test_taper_at_the_far_end_of_a_stay():
    """A stay tapered at its top: the dropout end is where it physically ends (the tang)."""
    frame = solve(dict(straight_defaults(), seat_stay_taper_end="top", seat_stay_taper_od=12.5,
                       seat_stay_taper_length=100.0))
    t = next(t for t in frame.tubes if t.name == "seat_stay_r")
    assert (t.taper_node, t.taper_offset) == ("ss_top_r", 0.0)
    assert tapers.od_at_node(frame, t, "ss_top_r") == 12.5
    assert tapers.od_at_node(frame, t, "ss_dropout_r") == 16.0
    with pytest.raises(ValueError):
        tapers.od_at_node(frame, t, "bb")


@pytest.mark.parametrize("tube, end, node", [
    ("top_tube", "seat", "st_tt"), ("top_tube", "head", "tt_ht"),
    ("down_tube", "bb", "bb"), ("down_tube", "head", "dt_ht"),
    ("seat_tube", "bb", "bb"), ("seat_tube", "top", "seat_tube_top"),
    ("chainstay_l", "bb", "cs_bb_l"), ("chainstay_r", "dropout", "cs_dropout_r"),
    ("seat_stay_l", "top", "ss_top_l"), ("seat_stay_l", "dropout", "ss_dropout_l"),
    ("fork_blade_r", "crown", "fork_crown_r"), ("fork_blade_l", "dropout", "fork_dropout_l"),
    ("steerer", "crown", "crown_race"), ("steerer", "top", "steerer_top"),
    ("head_tube", "top", "head_tube_top"), ("head_tube", "bottom", "head_tube_bottom"),
])
def test_every_choice_names_its_node(tube, end, node):
    """PRD 5.2: each tapered-end choice is the node at that end of the tube."""
    base = tube.removesuffix("_l").removesuffix("_r")
    frame = solve(dict(straight_defaults(), **{f"{base}_taper_end": end, f"{base}_taper_od": 12.5,
                                      f"{base}_taper_length": 50.0}))
    assert next(t for t in frame.tubes if t.name == tube).taper_node == node


# PRD 5.2: the stays that taper in a new design: (end diameter, length)
STAY_DEFAULTS = {"seat_stay": (12.5, 300.0), "chainstay": (16.0, 250.0)}


def test_params_and_groups():
    """PRD 5.2: three taper inputs per tube, in group Tapers, the group before Curves."""
    assert params.GROUPS == ("Layout", "Geometry", "Front end", "Rear triangle", "Tubes",
                             "Tapers", "Curves")
    assert params.GROUPS[-2] == "Tapers"
    assert len([p for p in params.PARAMS if p.group == "Tapers"]) == 24
    assert params.TAPER_ENDS == {t: ends for t, (_, ends) in EXPECTED.items()}
    for tube, (label, ends) in EXPECTED.items():
        end, od, length = (params.by_name(f"{tube}_taper_{k}") for k in ("end", "od", "length"))
        assert all(p.group == "Tapers" for p in (end, od, length))
        assert (end.label, od.label, length.label) == (
            f"{label} tapered end", f"{label} end diameter", f"{label} taper length")
        assert end.choices == tuple(c for c, _ in ends)
        assert end.choice_labels == tuple(s for _, s in ends)
        assert end.default == ends[0][0]
        assert (od.unit, od.minimum, od.maximum, od.step) == ("mm", 10, 60, params.STEP)
        # PRD 5.2: only the stays taper by default; the rest end at their own diameter
        stay_od, stay_length = STAY_DEFAULTS.get(tube, (params.by_name(f"{tube}_od").default, 0.0))
        assert od.default == stay_od
        assert (length.unit, length.minimum, length.maximum, length.step) == (
            "mm", 0, 2000, params.STEP)
        assert length.default == stay_length


def test_refusal_taper_too_long():
    """FR-5: a taper longer than the physical tube is refused, naming its length input
    (a short stay: no crash anywhere)."""
    values = dict(straight_defaults(), seat_stay_taper_od=12.5, seat_stay_taper_length=2000.0)
    frame, problems = check(values)
    solved = solve(values)
    physical = tapers.physical_length(solved, next(t for t in solved.tubes
                                                   if t.name == "seat_stay_l"))
    assert frame is None
    assert [(q.params, q.message) for q in problems] == [(
        ("seat_stay_taper_length",),
        f"The seat stay taper is 2000.0 mm long, longer than the seat stay itself "
        f"({physical:.1f} mm) (seat_stay_taper_length).")]
    # a taper as long as the tube is allowed (Review Focus 1)
    ok = dict(values, seat_stay_taper_length=math.floor(physical * 100) / 100)
    assert check(ok)[1] == []


def test_no_taper_refusal_when_straight():
    """FR-5: a straight design is never refused for a taper, however short the stay."""
    assert check(straight_defaults())[1] == []


def test_refusal_bore_closed():
    """FR-5: a wall of half the end diameter or more closes the bore at the taper's end."""
    low = dict(straight_defaults(), chainstay_wall=4.0, chainstay_taper_od=8.0,
               chainstay_taper_length=100.0)
    assert [p.params for p in validate(low)] == [("chainstay_taper_od",)]  # range first
    values = dict(straight_defaults(), chainstay_wall=5.0, chainstay_taper_od=10.0,
                  chainstay_taper_length=100.0)
    assert [(p.params, p.message) for p in validate(values)] == [(
        ("chainstay_wall", "chainstay_taper_od"),
        "Chainstay wall must be less than half the end diameter "
        "(chainstay_wall, chainstay_taper_od).")]
    assert validate(dict(values, chainstay_taper_length=0.0)) == []  # straight


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_v4_file_migrates_straight(layout):
    """FR-13: a version-4 file loads, gains every taper key as straight, solves as before,
    and saves as version 8 (which also gives it every bend key, straight, the wrap radius and
    a 25 mm tire)."""
    # V4_NUMBERS were recorded at a seat stay offset of 25, then the default: pinned.
    values = dict(straight_defaults(), layout=layout, chainstay_od=23.5, head_tube_od=40.0,
                  seat_stay_offset=25.0)
    v4 = {k: v for k, v in values.items()
          if "_taper_" not in k and "_bend" not in k and k not in ("ss_wrap_radius", "rear_tire_width")}
    assert len(v4) == len(values) - 24 - 24 - 2
    loaded = design_io.from_json(json.dumps({"format_version": 4, "values": v4}))
    for tube, (_, ends) in EXPECTED.items():
        assert loaded[f"{tube}_taper_end"] == ends[0][0]
        assert loaded[f"{tube}_taper_od"] == loaded[f"{tube}_od"]
        assert loaded[f"{tube}_taper_length"] == 0.0
    assert loaded["chainstay_taper_od"] == 23.5 and loaded["head_tube_taper_od"] == 40.0
    frame, problems = check(dict(loaded, chainstay_od=22.2, chainstay_taper_od=22.2,
                                 head_tube_od=36.0, head_tube_taper_od=36.0))
    assert problems == []
    assert all(t.taper_node is None for t in frame.tubes)
    assert {k: frame.numbers[k] for k in V4_NUMBERS[layout]} == pytest.approx(
        V4_NUMBERS[layout], rel=1e-12)
    saved = json.loads(design_io.to_json(loaded))
    assert saved["format_version"] == 8 == design_io.FORMAT_VERSION
    assert saved["values"] == loaded


def test_v4_file_with_typed_text_for_an_outside_diameter():
    """FR-13: the end diameter of a migrated tube is its stored outside diameter as stored,
    a number or not, as the page's upgrade of an autosave does: a version-4 file whose
    `chainstay_od` is "23.5x" gets `chainstay_taper_od` "23.5x", and the checks then report
    both as not a finite number (not the taper end diameter as missing)."""
    v4 = {k: v for k, v in straight_defaults().items()
          if "_taper_" not in k and "_bend" not in k and k not in ("ss_wrap_radius", "rear_tire_width")}
    v4["chainstay_od"] = "23.5x"
    assert design_io._migrate_v4(v4)["chainstay_taper_od"] == "23.5x"
    with pytest.raises(design_io.DesignError) as info:
        design_io.from_json(json.dumps({"format_version": 4, "values": v4}))
    problems = info.value.problems
    assert any(p.startswith("chainstay_od:") and "finite number" in p for p in problems)
    assert any(p.startswith("chainstay_taper_od:") and "finite number" in p for p in problems)
    assert not any("missing" in p for p in problems)
    # A tube whose outside diameter is absent gets no end diameter: from_json reports it.
    no_od = {k: v for k, v in v4.items() if k != "seat_stay_od"}
    assert "seat_stay_taper_od" not in design_io._migrate_v4(no_od)


def test_v4_file_with_taper_keys_is_refused():
    """FR-13: a version-4 file cannot carry the keys version 5 added."""
    v4 = {k: v for k, v in straight_defaults().items()
          if "_taper_" not in k and "_bend" not in k and k not in ("ss_wrap_radius", "rear_tire_width")}
    v4["seat_stay_taper_length"] = 10.0
    with pytest.raises(design_io.DesignError) as info:
        design_io.from_json(json.dumps({"format_version": 4, "values": v4}))
    assert info.value.problems == ["seat_stay_taper_length: unknown key"]


def test_v3_still_refused():
    """FR-13: a version-3 file is refused, as before, naming the current version, and
    nothing converts it."""
    v3 = {k: v for k, v in straight_defaults().items()
          if "_taper_" not in k and k not in ("rear_dropout", "front_dropout")}
    with pytest.raises(design_io.DesignError) as info:
        design_io.from_json(json.dumps({"format_version": 3, "values": v3}))
    missing = sorted(set(straight_defaults()) - set(v3))
    assert info.value.problems == ["format_version: expected 8, got 3"] + [
        f"{k}: missing" for k in missing]


PLATE_STAY = dict(straight_defaults(), rear_dropout="plate", seat_stay_taper_od=12.5,
                  seat_stay_taper_length=300.0)


def test_plate_stay_ends_at_its_node():
    """FR-11, PRD 5.2: with a plate a stay physically ends at its dropout node (as the 3D
    model builds it), so a taper there starts at the node, with no offset."""
    frame = solve(PLATE_STAY)
    t = next(t for t in frame.tubes if t.name == "seat_stay_l")
    assert (t.taper_node, t.taper_offset) == ("ss_dropout_l", 0.0)
    assert tapers.od_at_node(frame, t, "ss_dropout_l") == 12.5
    assert tapers.physical_length(frame, t) == math.dist(frame.nodes["ss_dropout_l"],
                                                         frame.nodes["ss_top_l"])
    # the other end of the pair, and a style that is not plate, are unchanged
    other = solve(dict(PLATE_STAY, rear_dropout="vertical"))
    assert next(t for t in other.tubes if t.name == "seat_stay_l").taper_offset > 0


def test_plate_front_blade_ends_at_its_node():
    """FR-11: the front dropout's style decides for the fork blades."""
    values = dict(straight_defaults(), front_dropout="plate", fork_blade_taper_od=20.0,
                  fork_blade_taper_length=100.0)
    t = next(t for t in solve(values).tubes if t.name == "fork_blade_l")
    assert t.taper_offset == 0.0
    # the rear style does not matter to a blade
    t = next(t for t in solve(dict(values, front_dropout="vertical", rear_dropout="plate")
                              ).tubes if t.name == "fork_blade_l")
    assert t.taper_offset > 0


def test_plate_taper_as_long_as_the_stay_is_allowed():
    """FR-5: with a plate the stay's physical length is node to node."""
    frame = solve(PLATE_STAY)
    physical = tapers.physical_length(frame, next(t for t in frame.tubes
                                                  if t.name == "seat_stay_l"))
    longest = math.floor(physical * 100) / 100
    assert check(dict(PLATE_STAY, seat_stay_taper_length=longest))[1] == []
    # longer than the stay minus its tang, but not than node to node: refused without a plate
    assert longest > math.dist(frame.nodes["ss_top_l"], frame.nodes["ss_dropout_l"]) - 30.0
    assert check(dict(PLATE_STAY, rear_dropout="vertical",
                      seat_stay_taper_length=longest))[1] != []


def test_no_refusal_for_a_straight_taper_length():
    """FR-5: a taper length longer than the tube is refused only for a real taper; with
    taper_od == od the tube is straight."""
    d = straight_defaults()
    values = dict(d, seat_stay_taper_od=d["seat_stay_od"], seat_stay_taper_length=2000.0)
    assert check(values)[1] == []
