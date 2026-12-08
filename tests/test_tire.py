# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The rear tire (PRD 5.2, FR-13, FR-19, FR-19a): its input, format 8, and what is drawn of it.

The oracles are written here, from the tire model of the PRD (a torus about the rear axle, axis
along y, tube radius w/2, center circle of radius R - w/2 in the mid-plane); nothing is taken
from sabcad.tire."""

import itertools
import json
import math
import re
from dataclasses import replace
from pathlib import Path

import pdf_tools
import pytest
from drawing_dump import dump
from fit import uncentered
from straight import straight_defaults
from test_along import Plane, ends
from test_side_page import CASES as SIDE_CASES
from test_strip_label import clearance

from sabcad import design_io
from sabcad.drawing.along import ALONG_LABEL_SIZE, LABEL_MIN_PX, chainstay_along, seat_stay_along
from sabcad.drawing.compose import page2_view, tab_views, whole_view_scale
from sabcad.drawing.dims import BREAK_CLEAR, break_arc
from sabcad.drawing.primitives import (TEXT_SIZE, Arc, Circle, Marked, Text, View,
                                       arc_points, text_box)
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import view_svg
from sabcad.params import MIGRATION_FILLS, by_name, defaults
from sabcad.tire import tire_side
from sabcad.validate import check


def _v7(**changes):
    """The values of a version-7 file: everything but the tire width."""
    values = {k: v for k, v in defaults().items() if k != "rear_tire_width"}
    values.update(changes)
    return values


def _load(version, values):
    return design_io.from_json(json.dumps({"format_version": version, "values": values}))


# ---- the input and format 8 -----------------------------------------------------------------

def test_the_input():
    """5.2: rear_tire_width, "Rear tire width", mm, 20-130, default 60, step 0.01, Rear triangle."""
    p = by_name("rear_tire_width")
    assert (p.label, p.unit, p.default, p.minimum, p.maximum, p.step, p.group) == (
        "Rear tire width", "mm", 60.0, 20, 130, 0.01, "Rear triangle")


def test_format_is_8():
    assert design_io.FORMAT_VERSION == 8
    assert json.loads(design_io.to_json(defaults()))["format_version"] == 8


def test_migration_fill_is_25():
    assert MIGRATION_FILLS[8] == {"rear_tire_width": 25.0}


@pytest.mark.parametrize("version", [7, 6, 5, 4])
def test_older_designs_get_a_25_mm_tire(version):
    """FR-13: every older design gets 25, not today's default 60, and keeps its other values."""
    values = _v7()
    if version <= 6:
        values = {k: v for k, v in values.items() if k != "ss_wrap_radius"}
    if version <= 5:
        values = {k: v for k, v in values.items() if "_bend" not in k}
    if version <= 4:
        values = {k: v for k, v in values.items() if "_taper_" not in k}
    loaded = _load(version, values)
    assert loaded["rear_tire_width"] == 25.0
    assert loaded["seat_angle"] == values["seat_angle"]


def test_a_version_7_file_cannot_carry_the_tire_key():
    with pytest.raises(design_io.DesignError) as err:
        _load(7, _v7(rear_tire_width=40.0))
    assert err.value.problems == ["rear_tire_width: unknown key"]


def test_a_version_8_file_must_carry_the_tire_key():
    with pytest.raises(design_io.DesignError) as err:
        _load(8, _v7())
    assert err.value.problems == ["rear_tire_width: missing"]


def test_tire_width_round_trips():
    values = dict(defaults(), rear_tire_width=47.25)
    assert design_io.from_json(design_io.to_json(values)) == values


# ---- what is drawn --------------------------------------------------------------------------
# The tire is a torus about the rear axle (axis along y), tube radius w/2, its center circle of
# radius R - w/2 in the mid-plane (y = 0). Both oracles below are written from that.

DESIGNS = {
    "defaults": {},
    "hellenic": {"layout": "hellenic"},
    "wraparound": {"ss_top_style": "wraparound"},
    "plate": {"rear_dropout": "plate"},
    "track": {"rear_dropout": "track"},
    "small wheel": {"rear_wheel_radius": 250.0},
}
WIDTHS = (20.0, 60.0, 130.0)


def _views(values):
    """(frame, side, seat stay along, chainstay along) of `values`, the tire drawn."""
    frame, problems = check(values)
    assert not problems, problems[0].message
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], tire=values)
    seat = seat_stay_along(frame, side, tire=values)
    chain = chainstay_along(frame, side, rear_old=values["rear_old"],
                            dropout_thickness=values["dropout_thickness"],
                            bb_shell_od=values["bb_shell_od"],
                            bb_shell_width=values["bb_shell_width"], tire=values)
    return frame, side, seat, chain


def _built(changes, width):
    values = {**defaults(), **changes, "rear_tire_width": width}
    return (values, *_views(values))


def _sections(view):
    """The items of the tire section groups of `view`."""
    return [it for m in view.items if isinstance(m, Marked) and m.tag == "RefTireSection"
            for it in m.items]


def _side_arcs(view):
    return [it for m in view.items if isinstance(m, Marked) and m.tag == "RefTire"
            for it in m.items]


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("pair", ["seat_stay", "chainstay"])
def test_section_circle_is_on_the_torus(name, pair, width):
    """FR-19a: the section circle of each along view, mapped back to 3D through that view's own
    placement (the left dropout end drawn at the image of the axle point A; a point q from it
    is at (q . d) along d and y = Y0 - q . n), lies on the torus about the axle,
    (sqrt(x^2 + z^2) - (R - w/2))^2 + y^2 = (w/2)^2, at 16 points, to 1e-6."""
    values, frame, side, seat, chain = _built(DESIGNS[name], width)
    view = seat if pair == "seat_stay" else chain
    plane = Plane(frame, pair)
    dl = ends(view, pair, plane)[0]
    (circle,) = _sections(view)
    assert isinstance(circle, Circle) and circle.style == "ref"
    assert circle.r == pytest.approx(width / 2, abs=1e-9)
    big_r = values["rear_wheel_radius"]
    for i in range(16):
        t = 2 * math.pi * i / 16
        q = (circle.center[0] + circle.r * math.cos(t) - dl[0],
             circle.center[1] + circle.r * math.sin(t) - dl[1])
        along = q[0] * plane.d[0] + q[1] * plane.d[1]
        y = plane.a[1] - (q[0] * plane.n[0] + q[1] * plane.n[1])
        rho = abs(along)  # the plane holds the axle line: x, z are `along` times d
        assert (rho - (big_r - width / 2)) ** 2 + y ** 2 == pytest.approx(
            (width / 2) ** 2, abs=1e-6)


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("pair", ["seat_stay", "chainstay"])
def test_section_circle_is_the_one_ahead_of_the_axle(pair, width):
    """FR-19a: only the circle ahead of the axle, towards the stays' far end, is drawn: its
    center's along coordinate is +(R - w/2) and its y is 0 (the bike's center plane)."""
    values, frame, side, seat, chain = _built({}, width)
    view = seat if pair == "seat_stay" else chain
    plane = Plane(frame, pair)
    dl = ends(view, pair, plane)[0]
    (circle,) = _sections(view)
    q = (circle.center[0] - dl[0], circle.center[1] - dl[1])
    assert q[0] * plane.d[0] + q[1] * plane.d[1] == pytest.approx(
        values["rear_wheel_radius"] - width / 2, abs=1e-9)
    assert plane.a[1] - (q[0] * plane.n[0] + q[1] * plane.n[1]) == pytest.approx(0.0, abs=1e-9)


def _angle(frame, name):
    """The direction (degrees) from the axle to the start node of the tube `name`."""
    axle = frame.nodes["rear_axle"]
    p = frame.nodes[next(t for t in frame.tubes if t.name == name).start]
    return math.degrees(math.atan2(p[2] - axle[2], p[0] - axle[0]))


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("name", ["defaults", "hellenic", "wraparound", "plate", "track"])
def test_side_arcs(name, width):
    """FR-19: two ref arcs about the rear axle, radii R and R - w, from the chainstay's chord
    direction (axle to its BB end node) to the seat stay's (axle to its top end node), the
    sector holding the seat tube and the BB; every arc point lies in that sector."""
    values, frame, side, *_ = _built(DESIGNS[name], width)
    arcs = tire_side(frame, values)
    axle = (frame.nodes["rear_axle"][0], frame.nodes["rear_axle"][2])
    assert [type(a) for a in arcs] == [Arc, Arc] and all(a.style == "ref" for a in arcs)
    lo, hi = _angle(frame, "chainstay_l"), _angle(frame, "seat_stay_l")
    assert lo < hi
    radii = (values["rear_wheel_radius"], values["rear_wheel_radius"] - width)
    for arc, radius in zip(arcs, radii):
        assert arc.center == pytest.approx(axle, abs=1e-9)
        assert arc.r == pytest.approx(radius, abs=1e-9)
        assert arc.start_deg == pytest.approx(lo, abs=1e-9)
        assert arc.end_deg == pytest.approx(hi, abs=1e-9)
        for x, y in arc_points(arc.center, arc.r, arc.start_deg, arc.end_deg):
            a = math.degrees(math.atan2(y - axle[1], x - axle[0]))
            assert lo - 1e-9 <= a <= hi + 1e-9


def test_the_sector_is_never_backwards():
    """FR-18a: the seat stay's top node lies on the seat tube (or the top tube) above the BB, so
    from the axle it is always counterclockwise of the BB end of the chainstay, which is always
    ahead of the axle: over a grid of the inputs that move them (seat stay offset, seat angle,
    BB drop, chainstay length, both layouts, capped and wrap-around tops), every valid design
    has the chainstay direction in (-90, 90) degrees and a sweep of 0 to 180 degrees, exclusive.
    The designs the grid makes that are refused are skipped: there is no drawing of them."""
    sweeps = []
    for layout, style in itertools.product(("diamond", "hellenic"), ("capped", "wraparound")):
        for offset, angle, drop, length in itertools.product(
                (-300.0, 0.0, 28.0, 200.0, 400.0, 600.0, 2000.0), (60.0, 73.0, 85.0),
                (-50.0, 70.0, 150.0), (350.0, 420.0, 700.0)):
            values = {**defaults(), "layout": layout, "ss_top_style": style,
                      "seat_stay_offset": offset, "seat_angle": angle, "bb_drop": drop,
                      "chainstay_length": length}
            frame, problems = check(values)
            if problems:
                continue
            lo, hi = _angle(frame, "chainstay_l"), _angle(frame, "seat_stay_l")
            assert -90 < lo < 90, (values, lo)
            assert 0 < hi - lo < 180, (values, lo, hi)
            sweeps.append(hi - lo)
    assert len(sweeps) > 100  # the grid reaches many valid designs, not a few


def test_side_arcs_by_hand_at_the_defaults():
    """The defaults by hand: the rear axle is 414.1255848 behind the BB and 70 above it; the
    chainstay's BB end is 420 from it, 70 below and 414.1255848 ahead, at atan(-70/414.1256) =
    -9.5940682 degrees; the seat stay's top node is 270.2787061 ahead and 400.5019399 above,
    at atan(400.5019/270.2787) = 55.9865574 degrees; radii 340 and 340 - 60 = 280."""
    values, frame, side, *_ = _built({}, 60.0)
    a1, a2 = tire_side(frame, values)
    assert a1.center == pytest.approx((-414.1255848169731, 70.0), abs=1e-6)
    assert (a1.r, a2.r) == (340.0, 280.0)
    assert a1.start_deg == pytest.approx(math.degrees(math.atan2(-70.0, 414.1255848169731)),
                                         abs=1e-9)
    assert a1.start_deg == pytest.approx(-9.5940682, abs=1e-6)
    assert a1.end_deg == pytest.approx(math.degrees(math.atan2(400.5019399, 270.2787061)),
                                       abs=1e-6)
    assert a1.end_deg == pytest.approx(55.9865574, abs=1e-6)


def _on_circle(piece, whole):
    """`piece` is a part of the arc `whole`: its circle and an angular range within it."""
    return (piece.style == "ref" and piece.center == pytest.approx(whole.center, abs=1e-9)
            and piece.r == pytest.approx(whole.r, abs=1e-9)
            and whole.start_deg - 1e-9 <= piece.start_deg < piece.end_deg
            <= whole.end_deg + 1e-9)


@pytest.mark.parametrize("name", ["defaults", "hellenic", "wraparound"])
def test_side_arcs_are_the_two_arcs_less_what_labels_hide(name):
    """FR-18: the tire's lines are broken behind the labels of the dimensions, as the dimension
    lines are: the side view's arcs are pieces of the two whole arcs, in order, and every label
    box is at least BREAK_CLEAR (less the sampling step) from every piece."""
    values, frame, side, *_ = _built(DESIGNS[name], 60.0)
    whole = tire_side(frame, values)
    pieces = _side_arcs(side)
    assert all(isinstance(p, Arc) for p in pieces)
    for arc in whole:
        mine = [p for p in pieces if p.r == pytest.approx(arc.r, abs=1e-9)]
        assert mine and all(_on_circle(p, arc) for p in mine)
        assert [p.start_deg for p in mine] == sorted(p.start_deg for p in mine)
        assert all(a.end_deg < b.start_deg for a, b in zip(mine, mine[1:]))
    for label in _all_texts(side.items):
        box = text_box(label)
        for p in pieces:
            pts = arc_points(p.center, p.r, p.start_deg, p.end_deg)
            gap = min(clearance(box, seg) for seg in zip(pts, pts[1:]))
            assert gap >= BREAK_CLEAR - 0.1, (label.text, gap)


def test_side_arcs_are_broken_behind_a_published_frames_labels():
    """FR-18: the Wilde Mean Jean S (a published frame, tests/data/reference_frames.py) has a
    dimension label on its tire's arc: the arcs are broken there, and no label touches them."""
    values = {**SIDE_CASES["Wilde Mean Jean S"], "rear_tire_width": 60.0}
    frame, side, *_ = _views(values)
    whole = tire_side(frame, values)
    pieces = _side_arcs(side)
    assert len(pieces) > len(whole)
    for label in _all_texts(side.items):
        for p in pieces:
            pts = arc_points(p.center, p.r, p.start_deg, p.end_deg)
            assert min(clearance(text_box(label), seg)
                       for seg in zip(pts, pts[1:])) >= BREAK_CLEAR - 0.1, label.text


def _all_texts(items):
    out = []
    for it in items:
        if isinstance(it, Marked):
            out += _all_texts(it.items)
        elif isinstance(it, Text):
            out.append(it)
    return out


def test_break_arc_cuts_the_arc_behind_a_label_and_nothing_else():
    """FR-18: an arc is cut where it passes behind a label (its box grown by BREAK_CLEAR), left
    whole where it does not, and dropped if the label hides it all."""
    arc = Arc((0.0, 0.0), 100.0, 0.0, 90.0, "ref")
    on_it = Text((100 * math.cos(math.radians(45)), 100 * math.sin(math.radians(45))), "5mm",
                 anchor="middle")
    pieces = break_arc(arc, [on_it])
    assert len(pieces) == 2
    assert pieces[0].start_deg == 0.0 and pieces[1].end_deg == 90.0
    assert 0.0 < pieces[0].end_deg < 45.0 < pieces[1].start_deg < 90.0
    for p in pieces:
        pts = arc_points(p.center, p.r, p.start_deg, p.end_deg)
        assert min(clearance(text_box(on_it), seg) for seg in zip(pts, pts[1:])) >= BREAK_CLEAR - 0.1
    assert break_arc(arc, [Text((500.0, 500.0), "far")]) == [arc]
    assert break_arc(arc, []) == [arc]
    at_start = Text((100.0, 0.0), "5mm", anchor="start")
    (rest,) = break_arc(arc, [at_start])
    assert rest.end_deg == 90.0 and rest.start_deg > 0.0
    huge = Text((0.0, 0.0), "x" * 100, size=200.0, anchor="start")
    assert break_arc(arc, [huge]) == []


def test_side_view_without_the_tire_has_no_arcs():
    values, frame, side, *_ = _built({}, 60.0)
    bare = side_view(frame, bb_shell_od=values["bb_shell_od"])
    assert _side_arcs(bare) == []
    assert bare.items == [i for i in side.items
                          if not (isinstance(i, Marked) and i.tag == "RefTire")]


def test_a_tire_wider_than_the_wheel_radius_is_drawn_without_a_crash():
    """Review Focus 2: a 130 mm tire on a 100 mm wheel radius would have a negative inner
    radius: no refusal, no crash; the outer arc and both sections are drawn."""
    values, frame, side, seat, chain = _built({"rear_wheel_radius": 100.0}, 130.0)
    assert [a.r for a in tire_side(frame, values)] == [100.0]
    assert {a.r for a in _side_arcs(side)} == {100.0}
    assert len(_sections(seat)) == len(_sections(chain)) == 1


# ---- invariance of everything else -----------------------------------------------------------

BASELINE = json.loads((Path(__file__).parent / "data" / "tire_baseline.json").read_text())
BASE_DESIGNS = {
    "straight": straight_defaults(),
    "curved defaults": defaults(),
    "straight hellenic": {**straight_defaults(), "layout": "hellenic"},
    "curved wraparound": {**defaults(), "ss_top_style": "wraparound"},
    "straight butted": {**straight_defaults(), "ss_top_style": "butted"},
    "straight plate": {**straight_defaults(), "rear_dropout": "plate"},
    "straight track": {**straight_defaults(), "rear_dropout": "track"},
}


def _without_crown(items):
    """`dump`ed items less the side view's crown outline group (FR-18), added after the baseline."""
    return [it for it in items if not (it[0] == "Marked" and it[1] == "OutlineCrown")]


def _without_ref(items):
    """`dump`ed items less those in the ref style (and the groups that held only those)."""
    out = []
    for it in items:
        if it[0] == "Marked":
            inner = _without_ref(it[2])
            if inner:
                out.append(["Marked", it[1], inner])
        elif it[1] != "ref":
            out.append(it)
    return out


def _moved(p, shift):
    return [p[0] + shift[0], p[1] + shift[1]]


def _expect_moved(item, shift):
    """The dumped `item` as it is after the whole view moves by `shift`."""
    kind = item[0]
    if kind == "Marked":
        return ["Marked", item[1], [_expect_moved(i, shift) for i in item[2]]]
    if kind == "Line":
        return [kind, item[1], _moved(item[2], shift), _moved(item[3], shift)]
    if kind == "Polyline":
        return [kind, item[1], item[2], [_moved(p, shift) for p in item[3]]]
    if kind in ("Circle", "Arc"):
        return [kind, item[1], _moved(item[2], shift), *item[3:]]
    return [kind, item[1], _moved(item[2], shift), *item[3:]]  # Text: at moved


def _close(a, b):
    """Dumped items equal, numbers to 1e-9."""
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(map(_close, a, b))
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= 1e-9
    return a == b


def _first_point(items):
    for it in items:
        if it[0] == "Marked":
            return _first_point(it[2])
        return it[2] if it[0] != "Polyline" else it[3][0]


@pytest.mark.parametrize("name", BASE_DESIGNS)
def test_existing_drawings_differ_only_by_ref_items_and_a_rigid_shift(name):
    """The design's drawings at the commit before the tire, recorded in
    tests/data/tire_baseline.json, against the same design now with the default tire: the side
    view's items that are not ref equal the baseline's exactly; each along view's items that
    are not ref equal the baseline's all moved by one vector along that view's normal (the
    change in D, never negative), to 1e-9. Nothing else is filtered."""
    values = {**BASE_DESIGNS[name], "rear_tire_width": 60.0}
    frame, side, seat, chain = _views(values)
    base = BASELINE[name]
    # The flat crown (FR-18) added the side view's OutlineCrown group, and nothing else.
    assert _without_crown(_without_ref(dump(side.items))) == base["side"]
    for view, key, pair in ((seat, "seat_stay_along", "seat_stay"),
                            (chain, "chainstay_along", "chainstay")):
        now, old = _without_ref(dump(view.items)), base[key]
        p, q = _first_point(now), _first_point(old)
        shift = (p[0] - q[0], p[1] - q[1])
        plane = Plane(frame, pair)
        assert abs(shift[0] * plane.d[0] + shift[1] * plane.d[1]) < 1e-9, key  # along n only
        assert shift[0] * plane.n[0] + shift[1] * plane.n[1] > -1e-9, key  # D does not shrink
        assert len(now) == len(old)
        for a, b in zip(now, old):
            assert _close(a, _expect_moved(b, shift)), (key, a[:2])


# ---- where it appears: the tabs, page 2, the PDF and the SVG ----------------------------------

TODAY = "2026-12-05"


def _tags(items):
    out = []
    for it in items:
        if isinstance(it, Marked):
            out += [it.tag, *_tags(it.items)]
    return out


def test_tabs_show_the_tire_on_the_side_and_chainstays_tabs():
    """FR-28: the Side tab has the side view's two arcs and the seat stay view's section; the
    Chainstays tab has the chainstay view's section; the Seat stays tab has no tire."""
    values = {**defaults(), "rear_tire_width": 60.0}
    frame, _ = check(values)
    views = tab_views(frame, values)
    side = _tags(views["side"].items)
    assert side.count("RefTire") == 1 and side.count("RefTireSection") == 1
    assert _tags(views["chainstays"].items).count("RefTireSection") == 1
    assert "RefTire" not in _tags(views["chainstays"].items)
    assert not [t for t in _tags(views["seatstays"].items) if t.startswith("RefTire")]


def test_page_2_has_the_arcs_and_both_sections_and_page_1_the_arcs():
    """FR-17: page 2 holds the side view with its arcs and both along views with their
    sections; the overview (page 1) is the side elevation at 1:N with the arcs, and has no
    section; page 3 has no tire."""
    values = {**defaults(), "rear_tire_width": 60.0}
    frame, _ = check(values)
    tags = _tags(page2_view(frame, values).items)
    assert tags.count("RefTire") == 1 and tags.count("RefTireSection") == 2
    streams = pdf_tools.content_streams(make_pdf(frame, values, TODAY))
    assert streams[1].count("/RefTire BMC") == 1 and streams[1].count("/RefTireSection BMC") == 2
    assert "/RefTire BMC" in streams[0] and "RefTireSection" not in streams[0]
    assert "RefTire" not in streams[2]


@pytest.mark.parametrize("name", ["defaults", "hellenic", "wraparound", "tall front end"])
def test_the_tab_and_page_2_place_the_along_views_alike_and_the_arcs_move_nothing(name):
    """FR-28, FR-18a: the Side tab is laid out without the arcs (they are inside the rear
    triangle, so they change neither its box nor its margin) and the arcs added after: its seat
    stay view is the one page 2 has (placed by the same 30 mm search), and its box is the box of
    the tab without the arcs. The arcs are in the tab and on page 2."""
    changes = {"tall front end": {"fork_length": 600.0, "head_tube_length": 300.0}}.get(
        name, DESIGNS.get(name))
    values = {**defaults(), **changes}
    frame, _ = check(values)
    tab = tab_views(frame, values)["side"]
    page = page2_view(frame, values)
    along = lambda view: [m for m in view.items if isinstance(m, Marked)  # noqa: E731
                          and m.tag == "seatstayalong"]
    # page 2 lays the rows out at the printed size, the tab at the size it shows them at
    # (FR-19a): the seat stay view is page 2's, laid at the tab's label size, its in-line labels
    # centered on their lines for the size shown
    size = max(ALONG_LABEL_SIZE, LABEL_MIN_PX / whole_view_scale(tab))
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], tire=values, dropouts=values)
    want = seat_stay_along(frame, side, tire=values, dropouts=values, label_size=size,
                          shown_size=max(TEXT_SIZE, LABEL_MIN_PX / whole_view_scale(tab)))
    assert len(along(tab)) == 1 and len(along(page)) == 1
    assert uncentered(along(tab)[0].items) == uncentered(want.items)  # but for the centering
    assert [m.tag for m in tab.items].count("RefTire") == 1
    assert [m.tag for m in page.items].count("RefTire") == 1
    bare = View("side", [m for m in tab.items if not (isinstance(m, Marked)
                                                      and m.tag == "RefTire")])
    assert tab.bbox() == pytest.approx(bare.bbox(), abs=1e-9)
    assert whole_view_scale(tab) == pytest.approx(whole_view_scale(bare), abs=1e-12)


def test_the_break_scale_counts_arcs_that_widen_the_box(monkeypatch):
    """FR-18a: nothing validates that the arcs stay inside the tab's box, so the tab breaks them
    at the scale of the tab with the whole arcs in it: a scale that is never larger than the
    actual tab's, so no label is larger on screen than the break assumed. Forced here: the
    outer arc is made 700 mm in radius and 120 degrees wider, which widens the box and
    shrinks the scale from 0.459 to 0.248 px/mm, and crosses labels; every label of the
    tab, enlarged to 9 px at the actual tab's scale, is still clear of every arc piece by
    BREAK_CLEAR of its enlarged size (less the sampling step)."""
    import sabcad.drawing.side as side_module

    real = side_module.tire_side
    monkeypatch.setattr(side_module, "tire_side", lambda frame, values: [
        replace(a, r=700.0, start_deg=a.start_deg - 60.0, end_deg=a.end_deg + 60.0)
        for a in real(frame, values)][:1])
    values = {**defaults(), "rear_tire_width": 60.0}
    frame, _ = check(values)
    tab = tab_views(frame, values)["side"]
    bare = View("side", [m for m in tab.items if not (isinstance(m, Marked)
                                                      and m.tag == "RefTire")])
    assert tab.bbox() != pytest.approx(bare.bbox(), abs=1.0)  # the arcs do widen the box
    k = whole_view_scale(tab)
    assert k < whole_view_scale(bare)
    pieces = [it for m in tab.items if isinstance(m, Marked) and m.tag == "RefTire"
              for it in m.items]
    assert pieces
    for label in _all_texts(tab.items):
        big = Text(label.at, label.text, max(label.size, 9.0 / k), label.anchor, label.angle_deg)
        for p in pieces:
            pts = arc_points(p.center, p.r, p.start_deg, p.end_deg)
            gap = min(clearance(text_box(big), seg) for seg in zip(pts, pts[1:]))
            assert gap >= BREAK_CLEAR * big.size / 3.5 - 0.1, (label.text, gap)


def test_the_tab_breaks_the_arcs_at_its_own_scale_and_the_page_at_print_size():
    """FR-18a: on the Side tab every label, enlarged to 9 px at the tab's whole-drawing scale
    (0.30 px/mm for a tall front end: labels 30 mm tall), is clear of every arc piece by
    BREAK_CLEAR of its enlarged size less the sampling step; on page 2 the labels are taken as
    printed, so its pieces are longer than the tab's."""
    values = {**defaults(), "fork_length": 600.0, "head_tube_length": 300.0}
    frame, _ = check(values)
    tab = tab_views(frame, values)["side"]
    k = whole_view_scale(tab)
    assert k < 0.35  # below the floor that an earlier version assumed
    pieces = [it for m in tab.items if isinstance(m, Marked) and m.tag == "RefTire"
              for it in m.items]
    for label in _all_texts(tab.items):
        big = Text(label.at, label.text, max(label.size, 9.0 / k), label.anchor, label.angle_deg)
        box = text_box(big)
        for p in pieces:
            pts = arc_points(p.center, p.r, p.start_deg, p.end_deg)
            gap = min(clearance(box, seg) for seg in zip(pts, pts[1:]))
            assert gap >= BREAK_CLEAR * big.size / 3.5 - 0.1, (label.text, gap)
    page = [it for m in page2_view(frame, values).items
            if isinstance(m, Marked) and m.tag == "RefTire" for it in m.items]
    sweep = lambda arcs: sum(a.end_deg - a.start_deg for a in arcs)  # noqa: E731
    assert sweep(page) > sweep(pieces)


def test_ref_style_in_the_pdf_and_the_svg_is_018_mm_and_continuous():
    """FR-21, FR-28: a ref line is 0.18 mm wide and continuous in the PDF (0.5102 pt, no dash)
    and in the SVG (stroke-width 0.18, no dasharray)."""
    values = {**defaults(), "rear_tire_width": 60.0}
    frame, _ = check(values)
    stream = pdf_tools.content_streams(make_pdf(frame, values, TODAY))[1]
    assert re.search(r"/RefTire BMC\n0\.5102 w \[\] 0 d\n", stream)
    paths = [p for p in pdf_tools.stroked_paths(stream) if p[0] and p[0][-1].startswith("RefTire")]
    # page 2: the two arcs, each in as many pieces as the labels leave, and the two sections
    assert len([p for p in paths if p[0][-1] == "RefTireSection"]) == 2
    assert len([p for p in paths if p[0][-1] == "RefTire"]) >= 2
    assert all(p[1] == pytest.approx(0.18 * 72 / 25.4, abs=1e-4) for p in paths)
    svg = view_svg(tab_views(frame, values)["side"])
    group = re.search(r'<g data-tag="RefTire">(.*?)</g>', svg).group(1)
    elements = re.findall(r"<polyline [^>]*/>", group)
    assert len(elements) >= 2
    assert all('stroke-width="0.18"' in e and "dasharray" not in e for e in elements)
    circle = re.search(r'<g data-tag="RefTireSection"><circle [^>]*/></g>', svg).group(0)
    assert 'stroke-width="0.18"' in circle and "dasharray" not in circle
