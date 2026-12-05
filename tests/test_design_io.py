# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Design file tests (FR-13: JSON design file with format version and every input)."""

import json
import os
import stat

import pytest

from sabcad import design_io
from sabcad.params import PARAMS, defaults
from straight import STRAIGHT_CURVES


def _doc(**changes):
    values = defaults()
    values.update(changes)
    return {"format_version": design_io.FORMAT_VERSION, "values": values}


def _problems(doc):
    with pytest.raises(design_io.DesignError) as info:
        design_io.from_json(json.dumps(doc))
    return info.value.problems


def test_round_trip():
    """FR-13: a design survives to_json then from_json unchanged."""
    assert design_io.from_json(design_io.to_json(defaults())) == defaults()


def test_int_values_load_as_float():
    """FR-13, FR-30: a number written without a decimal point (73, as JavaScript writes
    73.0) loads as a float, so to_json writes the same bytes whichever way it was written."""
    numbers = [p.name for p in PARAMS if not isinstance(p.default, str)]
    as_int = _doc(seat_angle=73, bb_drop=70)
    values = design_io.from_json(json.dumps(as_int))
    assert all(type(values[name]) is float for name in numbers)
    as_float = _doc(seat_angle=73.0, bb_drop=70.0)
    assert design_io.to_json(values) == design_io.to_json(
        design_io.from_json(json.dumps(as_float)))
    assert '"seat_angle": 73.0' in design_io.to_json(values)


def test_json_shape():
    """FR-13: the file carries a format version and a values object, sorted, indented."""
    text = design_io.to_json(defaults())
    doc = json.loads(text)
    assert doc["format_version"] == 8 == design_io.FORMAT_VERSION
    assert doc["values"] == defaults()
    assert list(doc["values"]) == sorted(doc["values"])
    assert text.startswith('{\n  "format_version"')


def test_unknown_key():
    """FR-13: an unknown key is reported by name."""
    doc = _doc()
    doc["values"]["wibble"] = 1
    problems = _problems(doc)
    assert len(problems) == 1 and "wibble" in problems[0]


def test_missing_key():
    """FR-13: a missing key is reported by name."""
    doc = _doc()
    del doc["values"]["bb_drop"]
    problems = _problems(doc)
    assert len(problems) == 1 and "bb_drop" in problems[0]


def test_wrong_type():
    """FR-13: a non-numeric value for a number is reported by name."""
    problems = _problems(_doc(head_angle="steep"))
    assert len(problems) == 1 and "head_angle" in problems[0]


def test_bool_is_not_a_number():
    """FR-13: true/false is not accepted as a number."""
    problems = _problems(_doc(bb_drop=True))
    assert len(problems) == 1 and "bb_drop" in problems[0]


def test_ranges_and_choices_left_to_validation():
    """FR-13, FR-5: the design file checks structure and types only.
    An out-of-range number and a layout that is text but not a listed choice load as
    they are; FR-5 validation (sabcad.validate) is the one place that rejects them."""
    values = design_io.from_json(json.dumps(_doc(head_angle=95, layout="recumbent")))
    assert values["head_angle"] == 95 and values["layout"] == "recumbent"


def test_choice_must_be_text():
    """FR-13: a choice value that is not text is a type fault, reported by name."""
    problems = _problems(_doc(layout=3))
    assert len(problems) == 1 and "layout" in problems[0]


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity", "1" + "0" * 400])
def test_number_must_be_finite(text):
    """FR-13: NaN, infinities and integers too large for a float are not numbers a
    design can hold; each is reported by name."""
    doc = json.dumps(_doc(bb_drop=12345)).replace("12345", text)
    with pytest.raises(design_io.DesignError) as info:
        design_io.from_json(doc)
    assert len(info.value.problems) == 1 and "bb_drop" in info.value.problems[0]


@pytest.mark.parametrize("literal, shown", [
    ("550.12", None), ("550", None), ("550.120", None), ("5.5012e2", None),
    ("550.126", "550.126"), ("5.50126e2", "550.126"),
    ("550.1200000000000000001", "550.1200000000000000001"),
    ("1000000000000000.001", "1000000000000000.001"), ("1000000000000000.01", None),
])
def test_decimal_problems_judged_from_text(literal, shown):
    """FR-15b: a value with more than two
    decimals is judged from the JSON text, so digits that a float would drop (550.12
    followed by 0...01, or a large magnitude with three decimals) still count; trailing
    zeros and exponents count by value. The message shows the value and names the
    parameter."""
    text = json.dumps(_doc(top_tube_length=12345)).replace("12345", literal)
    problems = design_io.decimal_problems(text)
    if shown:
        assert problems == [f"Top tube length {shown} has more than two decimals "
                            "(top_tube_length)."]
    else:
        assert problems == []


def test_decimal_problems_skip_non_numbers():
    """FR-15b: text, booleans, unknown keys and unparseable documents have no decimal
    problems; their faults are reported by from_json."""
    doc = _doc(design_name="a.125", bb_drop=True)
    doc["values"]["wibble"] = 1.125
    assert design_io.decimal_problems(json.dumps(doc)) == []
    assert design_io.decimal_problems("{not json") == []
    assert design_io.decimal_problems("[1.125]") == []


def test_wrong_version():
    """FR-13: an unsupported format version is reported."""
    doc = _doc()
    doc["format_version"] = 9
    problems = _problems(doc)
    assert problems == ["format_version: expected 8, got 9"]


def test_version_1_refused():
    """FR-13, FR-5: a version-1 file (the chainstay spacing at the BB as an input, no inset)
    is refused with the message naming the version, and is never read with the default
    inset. A version-2 file carrying the old input reports it as an unknown key."""
    old = defaults()
    del old["cs_inset_bb"]
    old["cs_spacing_bb"] = 48.0
    problems = _problems({"format_version": 1, "values": old})
    assert problems[0] == "format_version: expected 8, got 1"
    assert sum("format_version" in p for p in problems) == 1
    current = _doc(cs_spacing_bb=48.0)
    assert _problems(current) == ["cs_spacing_bb: unknown key"]


def test_version_2_refused():
    """FR-13, FR-5a: a version-2 file (the seat stays' centre spacing at the top as an
    input; no overlap, top style or cap angle) is refused with the message naming the
    version, and is never read with the default overlap. A current file carrying the old
    input reports it as an unknown key."""
    old = defaults()
    for name in ("ss_overlap", "ss_top_style", "ss_cap_angle"):
        del old[name]
    old["ss_spacing_top"] = 28.6
    problems = _problems({"format_version": 2, "values": old})
    assert problems[0] == "format_version: expected 8, got 2"
    assert sum("format_version" in p for p in problems) == 1
    assert _problems(_doc(ss_spacing_top=28.6)) == ["ss_spacing_top: unknown key"]


def test_version_3_refused():
    """FR-13, FR-11: a version-3 file (no dropout styles) is refused with the message naming
    the version, and nothing converts it: it is never read with the default styles. The
    missing style inputs are named too. A version-3 file that does carry the styles is
    refused all the same."""
    old = defaults()
    del old["rear_dropout"], old["front_dropout"]
    assert _problems({"format_version": 3, "values": old}) == [
        "format_version: expected 8, got 3", "front_dropout: missing", "rear_dropout: missing"]
    doc = _doc()
    doc["format_version"] = 3
    assert _problems(doc) == ["format_version: expected 8, got 3"]


def test_round_trip_dropout_styles():
    """FR-13, FR-11: every rear and front dropout style, track and plate among them, survives
    to_json then from_json unchanged, as the key."""
    for rear in ("vertical_hanger", "vertical", "track", "plate"):
        for front in ("vertical", "plate"):
            values = dict(defaults(), rear_dropout=rear, front_dropout=front)
            text = design_io.to_json(values)
            assert json.loads(text)["values"]["rear_dropout"] == rear
            assert design_io.from_json(text) == values, (rear, front)


def test_unknown_top_level_key():
    """FR-13: an unknown top-level key is reported, not ignored."""
    doc = _doc()
    doc["junk"] = 1
    problems = _problems(doc)
    assert len(problems) == 1 and "junk" in problems[0]


@pytest.mark.parametrize("version", [True, 4.0, "4", 5.0, "5", 6.0, "6", 7.0, "7", 8.0, "8"])
def test_version_must_be_exact_int(version):
    """FR-13: format_version true, 4.0 to 8.0 or the text is not the integer 8 (or 7, 6, 5 or 4)."""
    doc = _doc()
    doc["format_version"] = version
    problems = _problems(doc)
    assert len(problems) == 1 and "format_version" in problems[0]


def test_all_problems_reported_together():
    """FR-13: five different faults in one file yield five named problems."""
    doc = _doc(head_angle="steep")
    doc["format_version"] = 1
    doc["values"]["wibble"] = 1
    del doc["values"]["bb_drop"]
    doc["values"]["seat_angle"] = float("nan")
    problems = _problems(doc)
    assert len(problems) == 5
    for key in ("format_version", "wibble", "bb_drop", "head_angle", "seat_angle"):
        assert sum(key in p for p in problems) == 1, key


def test_not_json_and_not_object():
    """FR-13: unparseable text or a non-object document raises DesignError."""
    for text in ("{not json", "[1, 2]", '{"format_version": 1}'):
        with pytest.raises(design_io.DesignError):
            design_io.from_json(text)


def test_save_load(tmp_path):
    """FR-13: save then load returns equal values."""
    path = tmp_path / "bike.json"
    values = defaults()
    values["design_name"] = "Road"
    values["head_angle"] = 73.5
    design_io.save(path, values)
    assert design_io.load(path) == values
    assert [p.name for p in tmp_path.iterdir()] == ["bike.json"]


def test_save_permissions(tmp_path):
    """FR-13: a new file gets 0o666 & ~umask; an existing file keeps its mode."""
    umask = os.umask(0)
    os.umask(umask)
    new = tmp_path / "new.json"
    design_io.save(new, defaults())
    assert stat.S_IMODE(new.stat().st_mode) == 0o666 & ~umask
    old = tmp_path / "old.json"
    old.write_text("{}")
    os.chmod(old, 0o644)
    design_io.save(old, defaults())
    assert stat.S_IMODE(old.stat().st_mode) == 0o644


def test_load_missing_file_raises(tmp_path):
    """FR-13: a missing file raises OSError, not a silent default."""
    with pytest.raises(OSError):
        design_io.load(tmp_path / "absent.json")


def test_failed_save_raises_and_keeps_file(tmp_path):
    """FR-13: a save into a read-only folder raises and leaves the old file intact."""
    folder = tmp_path / "locked"
    folder.mkdir()
    path = folder / "bike.json"
    design_io.save(path, defaults())
    before = path.read_bytes()
    os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("cannot make folder read-only (running as root)")
        changed = defaults()
        changed["design_name"] = "Other"
        with pytest.raises(OSError):
            design_io.save(path, changed)
        assert path.read_bytes() == before
    finally:
        os.chmod(folder, stat.S_IRWXU)


def test_failed_save_invalid_values_writes_nothing(tmp_path):
    """FR-13: saving values with a type fault raises and leaves the file alone."""
    path = tmp_path / "bike.json"
    design_io.save(path, defaults())
    before = path.read_bytes()
    bad = defaults()
    bad["head_angle"] = "steep"
    with pytest.raises(design_io.DesignError):
        design_io.save(path, bad)
    assert path.read_bytes() == before


# ---- format 6: the bend inputs (curves plan, Task 2; FR-13) -----------------------------

BEND_KEYS = sorted(p.name for p in PARAMS if p.group == "Curves")
TAPER_KEYS = sorted(p.name for p in PARAMS if p.group == "Tapers")


def _v5(**changes):
    """The values of a version-5 file: no bend keys, and no wrap key."""
    values = {k: v for k, v in defaults().items() if k not in BEND_KEYS + ["ss_wrap_radius", "rear_tire_width"]}
    values.update(changes)
    return values


def _v4(**changes):
    """The values of a version-4 file: no taper, bend or wrap keys."""
    values = {k: v for k, v in defaults().items()
              if k not in BEND_KEYS + TAPER_KEYS + ["ss_wrap_radius", "rear_tire_width"]}
    values.update(changes)
    return values


def test_v5_file_migrates_with_straight_bends():
    """FR-13: a version-5 file gains all 24 bend keys at their format-6 values (offsets 0, so
    every tube stays straight, whatever the defaults are now), keeps its own values, and saves
    as version 8."""
    assert len(BEND_KEYS) == 24
    v5 = _v5(seat_angle=72.5, chainstay_taper_length=100.0)
    loaded = design_io.from_json(json.dumps({"format_version": 5, "values": v5}))
    for p in PARAMS:
        if p.name in BEND_KEYS:
            assert loaded[p.name] == STRAIGHT_CURVES[p.name], p.name
        elif p.name == "ss_wrap_radius":
            assert loaded[p.name] == 30.0
        elif p.name == "rear_tire_width":
            assert loaded[p.name] == 25.0
        else:
            assert loaded[p.name] == v5[p.name]
    assert all(loaded[k] == 0.0 for k in BEND_KEYS if k.endswith("_offset"))
    assert json.loads(design_io.to_json(loaded))["format_version"] == 8


def test_v4_file_migrates_through_5_to_6():
    """FR-13: a version-4 file migrates 4 to 5 (straight tapers, its own ODs) and 5 to 6
    (straight bends): it equals the same file written at version 5, migrated."""
    v4 = _v4(chainstay_od=23.5)
    via4 = design_io.from_json(json.dumps({"format_version": 4, "values": v4}))
    assert via4["chainstay_taper_od"] == 23.5 and via4["chainstay_taper_length"] == 0.0
    assert {k: via4[k] for k in BEND_KEYS} == STRAIGHT_CURVES
    v5 = {k: v for k, v in via4.items() if k not in BEND_KEYS + ["ss_wrap_radius", "rear_tire_width"]}
    assert via4 == design_io.from_json(json.dumps({"format_version": 5, "values": v5}))


def test_v5_file_with_bend_keys_is_refused():
    """FR-13: a version-5 file cannot carry the keys version 6 added; each is named."""
    v5 = _v5(chainstay_bend1_offset=10.0, fork_blade_bend2_radius=100.0)
    assert _problems({"format_version": 5, "values": v5}) == [
        "chainstay_bend1_offset: unknown key", "fork_blade_bend2_radius: unknown key"]


def test_v4_file_with_taper_or_bend_keys_is_refused():
    """FR-13: a version-4 file cannot carry the keys of versions 5 or 6."""
    v4 = _v4(seat_stay_taper_length=10.0, seat_stay_bend1_pos=250.0)
    assert _problems({"format_version": 4, "values": v4}) == [
        "seat_stay_bend1_pos: unknown key", "seat_stay_taper_length: unknown key"]


def test_version_3_and_below_refused_with_format_6():
    """FR-13: below 4 is refused, naming version 8, and nothing converts it."""
    for version in (1, 2, 3):
        problems = _problems({"format_version": version, "values": _v4()})
        assert problems[0] == f"format_version: expected 8, got {version}"


def test_current_file_must_carry_every_bend_key():
    """FR-13: a version-6 file missing a bend key is reported, not defaulted."""
    doc = _doc()
    del doc["values"]["chainstay_bend1_offset"]
    assert _problems(doc) == ["chainstay_bend1_offset: missing"]


def test_bend_values_round_trip():
    """FR-13: bend inputs survive to_json then from_json."""
    values = dict(defaults(), chainstay_bend1_offset=12.5, fork_blade_bend2_plane=45.0)
    assert design_io.from_json(design_io.to_json(values)) == values
