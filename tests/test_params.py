# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Parameter definition tests (PRD 5.2, FR-1, FR-2, FR-3)."""

import pytest

from sabcad import dropouts, params
from sabcad.stay_tops import STYLES

PRD_5_2_NAMES = [
    "seat_angle", "seat_tube_length", "seat_tube_extension", "top_tube_length",
    "head_angle", "head_tube_length", "top_tube_head_offset",
    "down_tube_head_offset", "bb_drop", "chainstay_length", "fork_length",
    "fork_rake", "lower_stack", "rear_wheel_radius", "front_wheel_radius",
    "layout", "seat_stay_offset", "hellenic_offset",
]
TUBE_NAMES = [
    f"{tube}_{part}"
    for tube in ("top_tube", "down_tube", "seat_tube", "chainstay",
                 "seat_stay", "fork_blade", "steerer", "head_tube")
    for part in ("od", "wall")
] + ["bb_shell_od", "bb_shell_width"]
REAR_FORK_NAMES = [
    "rear_old", "front_old", "cs_inset_bb", "cs_spacing_dropout",
    "ss_spacing_dropout", "ss_overlap", "ss_top_style", "ss_cap_angle", "ss_wrap_radius",
    "rear_tire_width", "fork_blade_spacing_crown",
    "steerer_length_above", "dropout_thickness", "rear_dropout", "front_dropout",
]
TAPER_NAMES = [
    f"{tube}_taper_{part}"
    for tube in ("top_tube", "down_tube", "seat_tube", "chainstay",
                 "seat_stay", "fork_blade", "steerer", "head_tube")
    for part in ("end", "od", "length")
]
BEND_NAMES = [
    f"{tube}_bend{k}_{part}"
    for tube in ("chainstay", "seat_stay", "fork_blade")
    for k in (1, 2)
    for part in ("pos", "offset", "plane", "radius")
]
EXTRA_NAMES = ["design_name"]  # used by the title block (FR-20)


def test_every_prd_input_is_defined():
    """FR-1: every input in PRD 5.2 (and the tube/rear/fork inputs) is a Param."""
    names = {p.name for p in params.PARAMS}
    expected = set(PRD_5_2_NAMES + TUBE_NAMES + REAR_FORK_NAMES + TAPER_NAMES
                + BEND_NAMES + EXTRA_NAMES)
    assert expected - names == set()
    assert names - expected == set()


def test_names_unique():
    """FR-1: one Param per input name."""
    names = [p.name for p in params.PARAMS]
    assert len(names) == len(set(names))


def test_groups_units_labels():
    """FR-1: each input has a form group, a known unit and a plain label."""
    for p in params.PARAMS:
        assert p.group in params.GROUPS, p.name
        assert p.unit in {"mm", "deg", ""}, p.name
        assert p.label and "(" not in p.label, p.name
    assert {p.group for p in params.PARAMS} == set(params.GROUPS)


def test_defaults_inside_range():
    """FR-2: every default is within its own range (or is a listed choice)."""
    for p in params.PARAMS:
        if p.choices is not None:
            assert p.default in p.choices, p.name
        elif isinstance(p.default, str):
            assert p.minimum is None and p.maximum is None, p.name
        else:
            assert p.minimum <= p.default <= p.maximum, p.name


def test_defaults_match_prd():
    """FR-1: defaults equal the PRD 5.2 defaults."""
    d = params.defaults()
    assert d["layout"] == "diamond"
    assert d["design_name"] == "Untitled"
    assert d["seat_angle"] == 73.0 and d["head_angle"] == 72.0
    assert d["seat_tube_length"] == 540 and d["top_tube_length"] == 550
    assert d["chainstay_length"] == 420 and d["bb_drop"] == 70
    assert d["rear_wheel_radius"] == 340 == d["front_wheel_radius"]
    assert d["seat_stay_offset"] == 28 and d["hellenic_offset"] == 120
    assert d["rear_old"] == 135 and d["front_old"] == 100
    assert d["top_tube_od"] == 28.6 and d["top_tube_wall"] == 0.8
    assert d["steerer_wall"] == 2.0 and d["bb_shell_width"] == 68.0
    assert set(d) == {p.name for p in params.PARAMS}


def test_ranges_follow_brief():
    """FR-2: ranges for angles, lengths, offsets, tubes."""
    def rng(name):
        p = params.by_name(name)
        return (p.minimum, p.maximum)

    assert rng("head_angle") == (45, 89)
    assert rng("seat_angle") == (45, 89)
    assert rng("bb_drop") == (0, 200)
    assert rng("seat_tube_length") == (1, 2000)
    assert rng("hellenic_offset") == (0, 300)
    assert rng("seat_tube_extension") == (0, 300)
    assert rng("front_wheel_radius") == (100, 500)
    assert rng("top_tube_od") == (10, 60)
    assert rng("rear_old") == (90, 200)
    assert rng("steerer_length_above") == (0, 300)


def test_wall_zero_allowed_for_solid():
    """FR-3: a wall of 0 means a solid tube and is within range."""
    walls = [p for p in params.PARAMS if p.name.endswith("_wall")]
    assert len(walls) == 8
    for p in walls:
        assert (p.minimum, p.maximum) == (0, 5), p.name


def test_layout_choices():
    """FR-1: layout is a choice of diamond or hellenic."""
    assert params.by_name("layout").choices == ("diamond", "hellenic")


def test_every_number_steps_by_hundredths():
    """FR-15b: every number input has step 0.01 (the form rounds what the design receives to
    the step's decimals); text and choice inputs have no step."""
    for p in params.PARAMS:
        if isinstance(p.default, str):
            assert p.step is None, p.name
        else:
            assert p.step == 0.01, p.name
            assert type(p.default) is float, p.name


def test_by_name_unknown_raises():
    """FR-2: an unknown input name is an error, not silently ignored."""
    with pytest.raises(KeyError):
        params.by_name("nope")


# name: (default, minimum, maximum, group) -- the PRD 5.2 inputs with their FR-1 groups.
EXPECTED = {
    "design_name": ("Untitled", None, None, "Layout"),
    "layout": ("diamond", None, None, "Layout"),
    "seat_angle": (73.0, 45, 89, "Geometry"),
    "head_angle": (72.0, 45, 89, "Front end"),
    "top_tube_od": (28.6, 10, 60, "Tubes"), "top_tube_wall": (0.8, 0, 5, "Tubes"),
    "down_tube_od": (31.8, 10, 60, "Tubes"), "down_tube_wall": (0.9, 0, 5, "Tubes"),
    "seat_tube_od": (28.6, 10, 60, "Tubes"), "seat_tube_wall": (0.9, 0, 5, "Tubes"),
    "chainstay_od": (22.2, 10, 60, "Tubes"), "chainstay_wall": (0.8, 0, 5, "Tubes"),
    "seat_stay_od": (16.0, 10, 60, "Tubes"), "seat_stay_wall": (0.8, 0, 5, "Tubes"),
    "fork_blade_od": (25.4, 10, 60, "Tubes"), "fork_blade_wall": (0.9, 0, 5, "Tubes"),
    "steerer_od": (28.6, 10, 60, "Tubes"), "steerer_wall": (2.0, 0, 5, "Tubes"),
    "head_tube_od": (36.0, 10, 60, "Tubes"), "head_tube_wall": (1.0, 0, 5, "Tubes"),
    "bb_shell_od": (38.0, 20, 60, "Tubes"),
    "bb_shell_width": (68.0, 60, 120, "Tubes"),
    "rear_old": (135, 90, 200, "Rear triangle"),
    "front_old": (100, 90, 200, "Front end"),
    # FR-5: the chainstay inset at the BB shell face replaces the center spacing there,
    # which is derived (PRD 5.3, 5.4).
    "cs_inset_bb": (0.5, -20, 30, "Rear triangle"),
    # FR-11: rear O.L.D. + plate thickness, the stay ends on the plate mid-plane
    "cs_spacing_dropout": (141, 60, 200, "Rear triangle"),
    "ss_spacing_dropout": (141, 60, 200, "Rear triangle"),
    # FR-5a: the seat stays' overlap on the tube they join replaces their center spacing at
    # the top, which is derived; the top's style and cap angle.
    "ss_overlap": (8.0, 1, 60, "Rear triangle"),
    "ss_top_style": ("capped", None, None, "Rear triangle"),
    "ss_cap_angle": (0.0, -30, 60, "Rear triangle"),
    "ss_wrap_radius": (30.0, 10, 200, "Rear triangle"),
    "rear_tire_width": (60.0, 20, 130, "Rear triangle"),
    "fork_blade_spacing_crown": (70, 30, 150, "Front end"),
    "steerer_length_above": (30, 0, 300, "Front end"),
    "dropout_thickness": (6, 2, 20, "Rear triangle"),
    # FR-11: the dropout styles, choices with no range.
    "rear_dropout": ("vertical_hanger", None, None, "Rear triangle"),
    "front_dropout": ("vertical", None, None, "Front end"),
    # PRD 5.2 lengths: 1-2000, bb_drop 0-200, offsets/extension 0-300, wheels 100-500
    "seat_tube_length": (540, 1, 2000, "Geometry"),
    "seat_tube_extension": (20, 0, 300, "Geometry"),
    "top_tube_length": (550, 1, 2000, "Geometry"),
    "head_tube_length": (140, 1, 2000, "Front end"),
    "top_tube_head_offset": (20, 0, 300, "Front end"),
    "down_tube_head_offset": (30, 0, 300, "Front end"),
    "bb_drop": (70, 0, 200, "Geometry"),
    "chainstay_length": (420, 1, 2000, "Rear triangle"),
    "fork_length": (370, 1, 2000, "Front end"),
    "fork_rake": (45, 0, 300, "Front end"),
    "lower_stack": (12, 0, 300, "Front end"),
    "rear_wheel_radius": (340, 100, 500, "Geometry"),
    "front_wheel_radius": (340, 100, 500, "Geometry"),
    "seat_stay_offset": (28, -300, 2000, "Rear triangle"),
    "hellenic_offset": (120, 0, 300, "Rear triangle"),
}


def test_expected_table_is_complete():
    """FR-1: the table covers every defined input (and no others)."""
    assert set(EXPECTED) | set(TAPER_NAMES) | set(BEND_NAMES) == {p.name for p in params.PARAMS}


def test_taper_inputs_are_tested_in_test_tapers():
    """The taper inputs' defaults, ranges, labels and choices are pinned in test_tapers."""
    assert not set(TAPER_NAMES) & set(EXPECTED)


def test_bend_inputs_are_tested_in_test_curves():
    """The bend inputs' defaults, ranges, labels and units are pinned in test_curves."""
    assert not set(BEND_NAMES) & set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_default_range_group(name):
    """FR-1, FR-3: each input has exactly its specified default, range and group."""
    default, lo, hi, group = EXPECTED[name]
    p = params.by_name(name)
    assert (p.default, p.minimum, p.maximum, p.group) == (default, lo, hi, group)


def test_chainstay_inset_replaces_spacing_input():
    """FR-5, PRD 5.2: the chainstay inset at the BB shell face is an input, "Chainstay inset
    at BB shell face" in mm, with a hint giving its sign; the center spacing at the BB is
    no longer an input (it is derived, PRD 5.3)."""
    p = params.by_name("cs_inset_bb")
    assert (p.label, p.unit, p.default, p.minimum, p.maximum, p.step, p.group) == (
        "Chainstay inset at BB shell face", "mm", 0.5, -20, 30, 0.01, "Rear triangle")
    assert p.hint == "positive: inside the shell face; negative: overhang"
    with pytest.raises(KeyError):
        params.by_name("cs_spacing_bb")


def test_hints():
    """FR-15b, FR-5a: a hint is optional. Only the inputs that need explaining have one: the
    seat stay offset (its sign), the chainstay inset (its sign), the seat stay overlap and the
    seat stay cap angle."""
    assert [p.name for p in params.PARAMS if p.hint is not None] == [
        "seat_stay_offset", "cs_inset_bb", "ss_overlap", "ss_cap_angle", "ss_wrap_radius"]


def test_seat_stay_top_inputs():
    """FR-5a, FR-15b: the seat stay tops are set by three inputs in the Rear triangle group:
    the overlap (mm, 1-60, default 8.0, which gives today's spacing), the top style (capped
    or butted, a choice like layout) and the cap angle (degrees, -30 to 60, default 0, square
    to the stay). Each label and hint is exact."""
    def row(name):
        p = params.by_name(name)
        return (p.label, p.unit, p.default, p.minimum, p.maximum, p.step, p.group, p.choices,
                p.hint)

    assert row("ss_overlap") == (
        "Seat stay overlap", "mm", 8.0, 1, 60, 0.01, "Rear triangle", None,
        "sideways overlap of each stay on the tube it joins")
    assert row("ss_top_style") == (
        "Seat stay top", "", "capped", None, None, None, "Rear triangle",
        ("capped", "butted", "wraparound"), None)
    assert row("ss_cap_angle") == (
        "Seat stay cap angle", "deg", 0.0, -30, 60, 0.01, "Rear triangle", None,
        "0 = square to the stay; + tilts toward level; ignored when butted")
    assert params.by_name("ss_top_style").choices == STYLES


def test_top_spacing_is_not_an_input():
    """FR-5a: the seat stays' center spacing at the top is derived from the overlap, so it is
    no longer an input."""
    with pytest.raises(KeyError):
        params.by_name("ss_spacing_top")


REAR_DROPOUT_LABELS = ("Vertical, with derailleur hanger", "Vertical, no hanger",
                       "Track end, rear-facing", "Plate (simple block)",
                       "Not listed (cut to fit)")


def test_dropout_inputs():
    """PRD 5.2, FR-11, FR-15b: the rear and front dropout styles are choice inputs with no
    unit, range, step or hint: the rear in the Rear triangle group right after the dropout
    thickness, the front in the Front end group right after the front O.L.D. Each label,
    choice, choice label and default is exact."""
    def row(name):
        p = params.by_name(name)
        return (p.label, p.unit, p.default, p.minimum, p.maximum, p.step, p.group, p.choices,
                p.choice_labels, p.hint)

    assert row("rear_dropout") == (
        "Rear dropout", "", "vertical_hanger", None, None, None, "Rear triangle",
        ("vertical_hanger", "vertical", "track", "plate", "cut_to_fit"), REAR_DROPOUT_LABELS,
        None)
    assert row("front_dropout") == (
        "Front dropout", "", "vertical", None, None, None, "Front end",
        ("vertical", "plate", "cut_to_fit"),
        ("Vertical fork end", "Plate (simple block)", "Not listed (cut to fit)"), None)
    assert params.by_name("rear_dropout").choices == dropouts.REAR_STYLES
    assert params.by_name("front_dropout").choices == dropouts.FRONT_STYLES
    assert dropouts.PLATE in dropouts.REAR_STYLES and dropouts.PLATE in dropouts.FRONT_STYLES
    names = [p.name for p in params.PARAMS]
    assert names[names.index("dropout_thickness") + 1] == "rear_dropout"
    assert names[names.index("front_old") + 1] == "front_dropout"


def test_choice_labels_pair_with_choices():
    """FR-15b: every choice input carries one label per choice, beside its choices in
    params (the one source); no other input has labels. Layout keeps "Diamond" and
    "Hellenic", and the seat stay top "Capped" and "Butted". A Param whose labels do not
    pair with its choices is refused when it is defined."""
    for p in params.PARAMS:
        if p.choices is None:
            assert p.choice_labels is None, p.name
        else:
            assert len(p.choice_labels) == len(p.choices), p.name
            assert all(isinstance(s, str) and s for s in p.choice_labels), p.name
    assert params.by_name("layout").choice_labels == ("Diamond", "Hellenic")
    assert params.by_name("ss_top_style").choice_labels == (
        "Capped", "Butted", "Wrap-around")
    shape = ("pick", "Pick", "", "a", None, None, None, "Layout")
    for kwargs in (dict(choices=("a", "b"), choice_labels=("A",)),
                   dict(choices=("a", "b")),
                   dict(choice_labels=("A", "B")),
                   dict(choices=("a", "b"), choice_labels=("A", "")),
                   dict(choices=("a", "b"), choice_labels=("A", 2))):
        with pytest.raises(ValueError, match="^pick: "):
            params.Param(*shape, **kwargs)
    assert params.Param(*shape, choices=("a", "b"), choice_labels=("A", "B")).choice_labels \
        == ("A", "B")


def test_choices_unique_text_with_default_among_them():
    """FR-15b, FR-2: a choice input's choices are unique text, so no two entries of the
    form's options can collapse into one, and its default is one of them. A Param that
    breaks either rule is refused when it is defined, naming the input. Every choice input
    in PARAMS keeps the rules."""
    for p in params.PARAMS:
        if p.choices is not None:
            assert all(isinstance(c, str) for c in p.choices), p.name
            assert len(set(p.choices)) == len(p.choices), p.name
            assert p.default in p.choices, p.name

    def pick(default="a", choices=("a", "b"), labels=("A", "B")):
        return params.Param("pick", "Pick", "", default, None, None, None, "Layout",
                            choices=choices, choice_labels=labels)

    assert pick().choices == ("a", "b")
    for kwargs in (dict(default="c"), dict(default=""), dict(choices=("a", "a")),
                   dict(choices=("a", 1)), dict(choices=("a", "b", "a"),
                                                labels=("A", "B", "C"))):
        with pytest.raises(ValueError, match="^pick: "):
            pick(**kwargs)
