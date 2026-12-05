# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""A migration fills an input a later format added with the value it had when that format was
current, never with today's default (PRD 5.2, FR-13), so changing a default never reshapes a
saved design. The expected values are literals, frozen here as they were when each format was
current."""

import json
import math

import pytest

from sabcad import design_io
from sabcad.curves import path_of
from sabcad.params import MIGRATION_FILLS, PARAMS, defaults
from sabcad.tapers import developed_length, od_along
from sabcad.validate import check

CURVE_KEYS = sorted(p.name for p in PARAMS if p.group == "Curves")

# The curve inputs as they were when format 6 was current: every offset 0 (straight).
FROZEN_CURVES = {
    f"{tube}_bend{k}_{what}": value
    for tube, positions, plane in (("chainstay", (150.0, 250.0), 0.0),
                                   ("seat_stay", (250.0, 400.0), 0.0),
                                   ("fork_blade", (60.0, 150.0), 90.0))
    for k, pos in enumerate(positions, 1)
    for what, value in (("pos", pos), ("offset", 0.0), ("plane", plane), ("radius", 150.0))
}

# The headline numbers of the design, recorded with straight stays: curving them moves no node.
HEADLINE = {
    "bb_height": 270.0, "stack": 549.9334874861313, "reach": 390.7570120728645,
    "wheelbase": 1008.1382399465529, "trail": 63.156896628466136,
    "effective_top_tube": 558.8885519589371, "front_center": 598.1229258723436,
    "down_tube_length": 615.401563107026,
}


def _v5(**changes):
    """The values of a version-5 file: no bend keys, no wrap key, no tire width."""
    values = {k: v for k, v in defaults().items()
              if k not in CURVE_KEYS + ["ss_wrap_radius", "rear_tire_width"]}
    values.update(changes)
    return values


def _migrated(version, values):
    return design_io.from_json(json.dumps({"format_version": version, "values": values}))


def test_frozen_curve_fills_are_the_format_6_values():
    assert len(FROZEN_CURVES) == 24
    assert MIGRATION_FILLS[6] == FROZEN_CURVES


def test_frozen_other_fills():
    assert MIGRATION_FILLS[7] == {"ss_wrap_radius": 30.0}
    assert MIGRATION_FILLS[8] == {"rear_tire_width": 25.0}
    taper = {}
    for tube, end in (("top_tube", "head"), ("down_tube", "bb"), ("seat_tube", "bb"),
                      ("chainstay", "dropout"), ("seat_stay", "dropout"),
                      ("fork_blade", "dropout"), ("steerer", "crown"),
                      ("head_tube", "bottom")):
        taper[f"{tube}_taper_end"] = end
        taper[f"{tube}_taper_length"] = 0.0
    assert MIGRATION_FILLS[5] == taper  # the end diameter is the stored tube's: not a fill


def test_format_5_design_migrates_straight_and_equals_the_same_design_built_straight():
    v5 = _v5(seat_angle=72.5)
    loaded = _migrated(5, v5)
    assert all(loaded[k] == 0.0 for k in CURVE_KEYS if k.endswith("_offset"))
    assert {k: loaded[k] for k in CURVE_KEYS} == FROZEN_CURVES
    straight = dict(v5, **FROZEN_CURVES, ss_wrap_radius=30.0, rear_tire_width=25.0)
    assert loaded == straight
    frame, problems = check(loaded)
    assert problems == []
    assert frame == check(straight)[0]
    assert all(not t.bends for t in frame.tubes)


def test_format_4_design_migrates_straight_too():
    v4 = {k: v for k, v in _v5().items() if "_taper_" not in k}
    loaded = _migrated(4, v4)
    assert {k: loaded[k] for k in CURVE_KEYS} == FROZEN_CURVES
    assert loaded["chainstay_taper_od"] == loaded["chainstay_od"]
    assert loaded["chainstay_taper_length"] == 0.0


FORMAT_5_TUBES = ("top_tube", "down_tube", "seat_tube", "chainstay", "seat_stay", "fork_blade",
                  "steerer", "head_tube")


def test_format_4_design_gains_exactly_the_format_5_taper_keys():
    """FR-13: a version-4 file gains the 16 frozen fills and one end diameter per tube of
    format 5, and nothing else, whatever tubes the tables hold today."""
    v4 = {k: v for k, v in _v5().items() if "_taper_" not in k}
    gained = set(design_io._migrate_v4(v4)) - set(v4)
    expected = {f"{t}_taper_{what}" for t in FORMAT_5_TUBES
                for what in ("end", "od", "length")}
    assert gained == expected
    assert len(expected) == 24 and set(MIGRATION_FILLS[5]) <= expected


def test_format_6_design_with_explicit_zeros_is_unchanged():
    v6 = dict(_v5(), **FROZEN_CURVES)
    assert _migrated(6, v6) == dict(v6, ss_wrap_radius=30.0, rear_tire_width=25.0)


def test_format_6_design_with_explicit_bends_keeps_them():
    v6 = dict(_v5(), **dict(FROZEN_CURVES, chainstay_bend1_offset=12.0))
    assert _migrated(6, v6)["chainstay_bend1_offset"] == 12.0


# ---- the new defaults (PRD 5.2) --------------------------------------------------------------

def test_defaults_bend_values():
    d = defaults()
    bends = {
        "chainstay": ((200.0, 20.0, 300.0), (330.0, 22.0, 300.0), 0.0),
        "seat_stay": ((250.0, 16.0, 300.0), (380.0, 10.0, 300.0), 0.0),
        "fork_blade": ((150.0, -22.0, 250.0), (150.0, 0.0, 150.0), 90.0),
    }
    for tube, (b1, b2, plane) in bends.items():
        for k, (pos, offset, radius) in enumerate((b1, b2), 1):
            got = tuple(d[f"{tube}_bend{k}_{n}"] for n in ("pos", "offset", "radius"))
            assert got == (pos, offset, radius), (tube, k)
            assert d[f"{tube}_bend{k}_plane"] == plane


def test_headline_numbers_are_those_of_the_straight_defaults():
    frame, problems = check(defaults())
    assert problems == []
    assert {k: frame.numbers[k] for k in HEADLINE} == pytest.approx(HEADLINE, rel=1e-9)


def _torus_clearance(frame, name, width, wheel_radius=340.0):
    """The least gap between a stay's surface and a tire of `width`, by the torus method: the
    tire is a torus about the rear axle (axis along y), tube radius width/2, its centre circle
    of radius R - width/2 in the mid-plane. A centre-line point's distance to the surface is
    hypot(rho - (R - w/2), y) - w/2, rho its distance from the axle axis in x-z; the gap is
    that minus the stay's local radius."""
    ax = frame.nodes["rear_axle"]
    tube = next(t for t in frame.tubes if t.name == name)
    path = path_of(frame.nodes, tube)
    total = developed_length(frame, tube)
    best = math.inf
    for i in range(4001):
        s = path.length * i / 4000
        x, y, z = (p - a for p, a in zip(path.point_at(s), ax))
        rho = math.hypot(x, z)
        gap = (math.hypot(rho - (wheel_radius - width / 2), y) - width / 2
               - od_along(tube, s, total) / 2)
        best = min(best, gap)
    return best


def test_default_stays_clear_a_60_mm_tire():
    """The design intent: the curved default stays visibly clear a 60 mm tire."""
    frame, _ = check(defaults())
    assert _torus_clearance(frame, "chainstay_l", 60.0) >= 12.6
    assert _torus_clearance(frame, "seat_stay_l", 60.0) >= 8.9


def test_the_straight_stays_would_not_clear_it():
    """The oracle sees the interference that curving the stays removes."""
    frame, _ = check(dict(defaults(), **FROZEN_CURVES))
    assert _torus_clearance(frame, "chainstay_l", 60.0) < -8.0
    assert _torus_clearance(frame, "seat_stay_l", 60.0) < -3.5
