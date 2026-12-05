# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Every diameter-dependent check uses the diameter where it applies (PRD FR-5, FR-5a, FR-11).

A tapered tube has a different outside diameter at each end. Each check reads the OD at the
end or point it concerns; the raw `Tube.od` stays only where the list in `od_sites.txt` says
the far, untapered end is meant.
"""

import math
import re
from dataclasses import replace
from pathlib import Path

import pytest

from dropout_frames import STRAIGHT_STAYS

from sabcad import tapers
from sabcad.dropouts import tang_radius, tube_band
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.stay_tops import length_to_tip, top_spacing
from sabcad.validate import check, validate

ROOT = Path(__file__).resolve().parent.parent
RECEIVER = {"diamond": "seat_tube", "hellenic": "top_tube"}  # the tube the stays join


def _straight(frame, name, od):
    """The frame with tube `name` straight at `od`."""
    tubes = tuple(replace(t, od=od, taper_node=None, taper_od=od, taper_length=0.0,
                          taper_offset=0.0) if t.name == name else t for t in frame.tubes)
    return replace(frame, tubes=tubes)


def test_tang_uses_dropout_end_od():
    """FR-11: the tang radius follows the OD at the stay's dropout end, where it stops."""
    values = dict(straight_defaults(), seat_stay_taper_od=12.5, seat_stay_taper_length=300.0)
    frame = solve(values)
    kw = {"old": values["rear_old"], "thickness": values["dropout_thickness"]}
    tapered = tang_radius(frame, "seat_stay_l", **kw)
    assert tapered == tang_radius(_straight(frame, "seat_stay_l", 12.5), "seat_stay_l", **kw)
    assert tapered != tang_radius(_straight(frame, "seat_stay_l", 16.0), "seat_stay_l", **kw)


def test_bb_inset_uses_bb_end_od():
    """FR-5: the chainstay's inset and overhang warning follow its OD at the BB end."""
    tapered = dict(straight_defaults(), chainstay_taper_end="bb", chainstay_taper_od=19.0,
                   chainstay_taper_length=100.0, cs_inset_bb=-2.0)
    straight = dict(straight_defaults(), chainstay_od=19.0, cs_inset_bb=-2.0)
    a, problems = check(tapered)
    assert problems == []
    b, problems = check(straight)
    assert problems == []
    assert a.numbers["cs_spacing_bb"] == b.numbers["cs_spacing_bb"]
    assert a.warnings == b.warnings and a.warnings
    # The dropout end is not the BB end: that taper leaves the BB-end OD, 16, to the inset.
    far = dict(tapered, chainstay_taper_end="dropout")
    assert solve(far).numbers["cs_spacing_bb"] == solve(straight_defaults() | {"cs_inset_bb": -2.0}
                                                        ).numbers["cs_spacing_bb"]


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_stay_top_uses_top_end_od(layout):
    """FR-5, FR-5a: a seat stay tapered at its top, 16 to 14, has the cap reach, the overlap
    and the far-side checks of a straight 14 stay."""
    base = dict(straight_defaults(), layout=layout, ss_top_style="butted", ss_overlap=10.0)
    tapered = dict(base, seat_stay_taper_end="top", seat_stay_taper_od=14.0,
                   seat_stay_taper_length=100.0)
    straight = dict(base, seat_stay_od=14.0)
    a, problems = check(tapered)
    assert problems == []
    b, problems = check(straight)
    assert problems == []
    for key in ("ss_spacing_top", "seat_stay_tip"):
        assert a.numbers[key] == b.numbers[key]
    assert a.warnings == b.warnings and a.warnings  # butted, partial overlap: both warn
    # The cap reach: a capped, tilted top.
    capped = dict(tapered, ss_top_style="capped", ss_cap_angle=20.0)
    assert (solve(capped).numbers["seat_stay_tip"]
            == solve(dict(straight, ss_top_style="capped", ss_cap_angle=20.0)
                     ).numbers["seat_stay_tip"])
    # The far-side check: 43 mm overlaps a 28.6 + 16 mm pair, but not 28.6 + 14.
    big = dict(tapered, ss_overlap=43.0)
    refused = [p for p in validate(big) if "far side" in p.message]
    assert len(refused) == 1 and "at most 41.6 mm" in refused[0].message
    assert [p.message for p in validate(dict(big, seat_stay_taper_od=16.0))
            if "far side" in p.message] == []  # straight 16: limit 43.6


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_receiver_od_at_joint(layout):
    """FR-5a: the stay-top checks use the receiving tube's OD where the stay joins it, the
    profile at the top node's place on its center line, not its plain OD."""
    tube = RECEIVER[layout]
    end = {"seat_tube": "top", "top_tube": "seat"}[tube]
    values = dict(straight_defaults(), layout=layout, **{f"{tube}_taper_end": end,
                  f"{tube}_taper_od": 31.8, f"{tube}_taper_length": 400.0})
    frame, problems = check(values)
    assert problems == []
    t = next(t for t in frame.tubes if t.name == tube)
    joint = tapers.od_at(t, math.dist(frame.nodes[t.taper_node], frame.nodes["ss_top"]))
    assert 28.6 < joint < 31.8  # the joint lies inside the taper
    od = values["seat_stay_od"]
    assert frame.numbers["ss_spacing_top"] == top_spacing(joint, od, values["ss_overlap"])
    assert frame.numbers["ss_spacing_top"] != top_spacing(28.6, od, values["ss_overlap"])
    n = frame.nodes
    assert frame.numbers["seat_stay_tip"] == length_to_tip(
        dropout_end=n["ss_dropout_l"], top_node=n["ss_top_l"], stay_od=od,
        style=values["ss_top_style"], cap_angle_deg=values["ss_cap_angle"],
        receiving_axis=(n[t.start], n[t.end]), receiving_od=joint)
    # The far-side limit follows the joint OD too: a narrowing taper lowers it below 43.6.
    narrow = dict(values, **{f"{tube}_taper_od": 20.0, "ss_overlap": 43.0})
    far = [p for p in check(narrow)[1] if "far side" in p.message]
    assert len(far) == 1
    frame = solve(narrow)
    t = next(t for t in frame.tubes if t.name == tube)
    joint = tapers.od_at(t, math.dist(frame.nodes[t.taper_node], frame.nodes["ss_top"]))
    assert f"at most {joint + od - 1:g} mm" in far[0].message


def _widths(poly):
    """Widths across a band from its points: first and last point, for a 4 or 6 point band."""
    k = len(poly)
    return [math.dist(poly[i], poly[k - 1 - i]) for i in range(k // 2)]


def test_dropout_rectangle_follows_profile():
    """FR-11: the hidden-line band is the profile polygon, 4 points when it is a rectangle
    or one trapezoid, 6 when the taper ends along the tube."""
    straight = solve(dict(straight_defaults(), **STRAIGHT_STAYS))
    assert len(tube_band(straight, "seat_stay_l", start="tang")) == 4
    assert _widths(tube_band(straight, "seat_stay_l", start="tang")) == pytest.approx(
        [16.0, 16.0])

    # The default seat stay tapers (PRD 5.2) over less than its length: 6 points, the end
    # diameter at the tang, then the stay's own diameter.
    d = straight_defaults()
    frame = solve(d)
    stay = next(t for t in frame.tubes if t.name == "seat_stay_l")
    assert d["seat_stay_taper_length"] < tapers.physical_length(frame, stay)
    band = tube_band(frame, "seat_stay_l", start="tang")
    assert len(band) == 6
    assert _widths(band) == pytest.approx(
        [d["seat_stay_taper_od"], d["seat_stay_od"], d["seat_stay_od"]])

    short = solve(dict(straight_defaults(), seat_stay_taper_od=12.5, seat_stay_taper_length=100.0))
    band = tube_band(short, "seat_stay_l", start="tang")
    assert len(band) == 6
    assert _widths(band) == pytest.approx([12.5, 16.0, 16.0])

    whole = solve(straight_defaults())
    stay = next(t for t in whole.tubes if t.name == "seat_stay_l")
    full = solve(dict(straight_defaults(), seat_stay_taper_od=12.5,
                      seat_stay_taper_length=tapers.physical_length(whole, stay)))
    band = tube_band(full, "seat_stay_l", start="tang")
    assert len(band) == 4
    assert _widths(band) == pytest.approx([12.5, 16.0])

    # A taper at the top end (the far end of the band) puts the narrow width there.
    top = solve(dict(straight_defaults(), seat_stay_taper_end="top", seat_stay_taper_od=12.5,
                     seat_stay_taper_length=100.0))
    band = tube_band(top, "seat_stay_l", start="tang")
    assert len(band) == 6
    assert _widths(band) == pytest.approx([16.0, 16.0, 12.5])


def test_band_is_convex_and_counter_clockwise():
    """The band is used as a cover polygon, so a narrowing taper keeps it convex and
    counter-clockwise (a flare is a hexagon with a reflex corner at the break)."""
    for values in (dict(seat_stay_taper_od=12.5, seat_stay_taper_length=100.0),
                   dict(seat_stay_taper_end="top", seat_stay_taper_od=12.5,
                        seat_stay_taper_length=100.0)):
        band = tube_band(solve(dict(straight_defaults(), **values)), "seat_stay_l", start="tang")
        turns = [(b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                 for a, b, c in zip(band, band[1:] + band[:1], band[2:] + band[:2])]
        assert all(t > 0 for t in turns)


# --- The list of every place a tube's OD is read ------------------------------------------

SITE = re.compile(r'\.od\b|_od"\]|od=')
LISTED = re.compile(r"^(?P<where>\S+:\d+)\s+(?P<end>.+)$")


def _sites():
    found = []
    for folder in ("sabcad", "sabcad_3d"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if SITE.search(line):
                    found.append(f"{path.relative_to(ROOT).as_posix()}:{number}")
    return found


def _listed():
    listed = {}
    for line in (ROOT / "tests" / "od_sites.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            m = LISTED.match(line)
            assert m, f"od_sites.txt: no file:line and end in {line!r}"
            listed[m["where"]] = m["end"]
    return listed


def test_all_od_sites_listed():
    """Every use of a tube's OD in the source is in tests/od_sites.txt with its file:line and
    the end it uses, so a new one is noticed and reviewed. Both ways: a listed line that no
    longer reads an OD is stale."""
    found, listed = set(_sites()), _listed()
    assert sorted(found - listed.keys()) == [], "OD uses missing from tests/od_sites.txt"
    assert sorted(listed.keys() - found) == [], "stale lines in tests/od_sites.txt"
    assert all(end.strip() for end in listed.values())


# --- The chainstay joint's refusals name the diameter they used ----------------------------

BB_REFUSALS = [  # a chainstay tapered at bb: the inputs that make each refusal
    {"chainstay_taper_od": 40.0},  # at least as wide as the shell
    {"chainstay_taper_od": 20.0, "cs_inset_bb": 30.0},  # inset out of reach
    {"chainstay_taper_od": 20.0, "chainstay_length": 60.0, "bb_drop": 10.0},  # short stays
    # (The empty-bracket refusal, _BRACKET_PARAMS, needs a chainstay OD of twice the shell
    # width at least, which the shell's own OD range keeps out of reach through the inputs.)
]


@pytest.mark.parametrize("overrides", BB_REFUSALS)
def test_bb_refusals_name_the_taper_diameter(overrides):
    """FR-5: a chainstay tapered at its BB end gives the joint its taper diameter, so each
    joint refusal names `chainstay_taper_od` in place of `chainstay_od`, in its inputs and
    in its text; a straight chainstay still names `chainstay_od`."""
    values = dict(straight_defaults(), chainstay_taper_end="bb", chainstay_taper_length=100.0,
                  **overrides)
    problems = check(values)[1]
    assert len(problems) == 1
    assert "chainstay_taper_od" in problems[0].params
    assert "chainstay_od" not in problems[0].params
    assert "chainstay_taper_od" in problems[0].message
    assert "chainstay_od" not in problems[0].message
    straight = {k: v for k, v in overrides.items() if k != "chainstay_taper_od"}
    other = check(dict(straight_defaults(), chainstay_od=overrides["chainstay_taper_od"],
                       **straight))[1]
    assert len(other) == 1
    assert "chainstay_od" in other[0].params and "chainstay_taper_od" not in other[0].params
