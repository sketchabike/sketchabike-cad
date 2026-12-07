# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each screen tab shows, and that their labels are clear at the whole-drawing
view (PRD FR-28; the estimate of tests/fit.py, the browser tests being the gate)."""

import pytest
from test_strip_label import clearance
from fit import (B_BENDS, _segments, CASES, enlarged, frame_of, label_overlaps, margin_of, near_lines,
                 px_per_mm, texts)

from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.primitives import Arc, Circle, Marked, Text, View, text_box
from sabcad.drawing.compose import TAB_GAP, page2_view, page3_views, tab_views
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views
from sabcad.params import defaults

CASES_PLUS = {**CASES,
              "B butted ss_overlap 13": {**defaults(), **B_BENDS, "ss_top_style": "butted",
                                         "ss_overlap": 13.0}}


# The tall design (tests/fit.py) makes a large drawing, whose Side tab scale (0.30 px/mm) is below
# that of every other case: the tire's arcs must clear the labels there too.
TIRE_CASES = CASES_PLUS


def solved(name):
    values = TIRE_CASES[name]
    return frame_of(values), values


def rear_args(values):
    return dict(rear_old=values["rear_old"], dropout_thickness=values["dropout_thickness"])


def chainstay_args(values):
    return dict(rear_args(values), bb_shell_od=values["bb_shell_od"],
                bb_shell_width=values["bb_shell_width"])


@pytest.mark.parametrize("name", ["defaults", "B wraparound"])
def test_tabs_hold_their_views(name):
    """FR-28: Side = the side view and the seat stay view; Chainstays = the dropout view, the
    chainstay view and chainstay_true, left to right; Seat stays = seat_stay_true (the wrap's
    second row below)."""
    frame, values = solved(name)
    views = tab_views(frame, values)
    assert list(views) == ["side", "chainstays", "seatstays"]
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
    assert views["side"].items[:len(side.items)] == side.items
    arcs, extra = views["side"].items[len(side.items):]
    assert arcs.tag == "RefTire" and extra.tag == "seatstayalong"
    rear = {v.name: v for v in rear_views(
        frame, **rear_args(values), ss_top_style=values["ss_top_style"],
        ss_cap_angle=values["ss_cap_angle"], rear_dropout=values["rear_dropout"])}
    assert [m.tag for m in views["chainstays"].items] == ["dropoutside", "chainstayalong",
                                                          "chainstaytrue"]
    want = combine_views([rear["dropout_side"],
                          chainstay_along(frame, side, **chainstay_args(values), tire=values,
                                          dropouts=values),
                          rear["chainstay_true"]], gap=TAB_GAP)
    assert views["chainstays"] == want
    assert views["seatstays"] == combine_views([rear["seat_stay_true"]],
                                               below=second_row(frame), gap=TAB_GAP)
    assert extra.items == tuple(seat_stay_along(frame, side, tire=values, dropouts=values).items)


@pytest.mark.parametrize("name", CASES_PLUS)
@pytest.mark.parametrize("tab", ["side", "chainstays", "seatstays"])
def test_tab_labels_clear_at_fit(name, tab):
    """FR-28 (estimate; the browser test is the gate): at each tab's whole view no two enlarged
    labels overlap, and every along-view and strip label is >= 2 px from every line of its own
    view."""
    view = tab_views(*solved(name))[tab]
    k = px_per_mm(view)
    assert label_overlaps(view, k) == []
    assert near_lines(view, k, r"^(seatstay|chainstay)(true|along)$") == []


@pytest.mark.parametrize("name", CASES_PLUS)
@pytest.mark.parametrize("tab", ["side", "chainstays", "seatstays"])
def test_tab_labels_inside_the_view_at_fit(name, tab):
    """FR-28 (estimate; the browser test is the gate): at each tab's whole view every label,
    enlarged to 9 px about its anchor, lies inside the view's box: the drawing's bbox and its
    margin."""
    view = tab_views(*solved(name))[tab]
    k, m = px_per_mm(view), margin_of(view)
    x0, y0, x1, y1 = view.bbox()
    for t in texts(view):
        for x, y in enlarged(t, k):
            assert x0 - m - 1e-6 <= x <= x1 + m + 1e-6, (tab, t.text)
            assert y0 - m - 1e-6 <= y <= y1 + m + 1e-6, (tab, t.text)


ANGLE_TAGS = ("DimSeatAngle", "DimHeadAngle")


def _angle_gaps(view, k, enlarge=True):
    """(label, tag, gap in px to the nearest line of any other group, gap in px to its own arc)
    for each angle label of `view`, at `k` px/mm: enlarged as near_lines enlarges it (9 px
    about its anchor; ink from the baseline up when it has no descenders), or as printed."""
    out = []
    for tag in ANGLE_TAGS:
        [group] = [m for m in view.items if isinstance(m, Marked) and m.tag == tag] or \
            [m for m in view.items[0].items if isinstance(m, Marked) and m.tag == tag]
        arcs = [i for i in group.items if isinstance(i, Arc)]
        [label] = texts(group)
        mine = set(_segments(group.items))
        others = [seg for seg in _segments(view.items) if seg not in mine]
        box = enlarged(label, k) if enlarge else text_box(label)
        if not set(label.text) & set("gjpqy,;()[]{}|_@"):
            lift = [(box[3][0] - box[0][0]) * 0.2, (box[3][1] - box[0][1]) * 0.2]
            box = [(box[0][0] + lift[0], box[0][1] + lift[1]),
                   (box[1][0] + lift[0], box[1][1] + lift[1]), *box[2:]]
        own = min(clearance(box, seg) * k for seg in _segments(arcs))
        far = min(clearance(box, seg) * k for seg in others)
        out.append((label.text, tag, far, own))
    return out


@pytest.mark.parametrize("name", CASES_PLUS)
def test_angle_labels_clear_lines_at_fit(name):
    """FR-18, FR-28: at the Side tab's whole view each angle label, enlarged to 9 px about its
    anchor, is at least 2 screen px from every line and arc outside its own group, and never
    touches its own arc: it grows away from it, so "73.0\u00b0" clears its arc."""
    view = tab_views(*solved(name))["side"]
    for text, tag, far, own in _angle_gaps(view, px_per_mm(view)):
        assert far >= 2.0, (text, tag, far)
        assert own > 0.0, (text, tag, own)


def _find(items, tag):
    """The Marked group `tag`, wherever it lies in `items`."""
    for it in items:
        if isinstance(it, Marked):
            if it.tag == tag:
                return it
            found = _find(it.items, tag)
            if found:
                return found
    return None


def _own_arc_gap(view, tag, k, enlarge):
    """(the label's gap in px to its own arc, whether it lies above the arc's vertex) for the angle
    label of group `tag` of `view`, enlarged at `k` px/mm as near_lines enlarges it, or as printed."""
    group = _find(view.items, tag)
    [arc] = [i for i in group.items if isinstance(i, Arc)]
    [label] = texts(group)
    box = enlarged(label, k) if enlarge else text_box(label)
    lift = [(box[3][0] - box[0][0]) * 0.2, (box[3][1] - box[0][1]) * 0.2]  # no descenders
    box = [(box[0][0] + lift[0], box[0][1] + lift[1]), (box[1][0] + lift[0], box[1][1] + lift[1]),
           *box[2:]]
    gap = min(clearance(box, seg) * k for seg in _segments([arc]))
    return gap, label.at[1] > arc.center[1]


@pytest.mark.parametrize("name", CASES_PLUS)
def test_stay_angle_label_beside_its_arc(name):
    """FR-18, FR-28: the rear stay angle's label never touches its own arc on the Chainstays tab,
    enlarged to 9 px about its anchor, and on page 3 at printed size its box is beside the arc; each
    angle label (seat, head, stay) lies above its arc's vertex, the condition under which angle_dim's
    anchor makes it grow away from the arc."""
    frame, values = solved(name)
    chain = tab_views(frame, values)["chainstays"]
    gap, above = _own_arc_gap(chain, "DimStayAngle", px_per_mm(chain), True)
    assert gap > 0.0 and above, (name, gap, above)
    dropout = next(v for v in page3_views(frame, values) if v.name == "dropout_side")
    gap, above = _own_arc_gap(dropout, "DimStayAngle", 1.0, False)
    assert gap > 0.0 and above, (name, gap, above)
    side = tab_views(frame, values)["side"]
    for tag in ANGLE_TAGS:
        assert _own_arc_gap(side, tag, px_per_mm(side), True)[1], (name, tag)


ANGLES = (60.0, 65.0, 70.0, 75.0, 80.0, 85.0)


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize("param", ["seat_angle", "head_angle"])
def test_angle_labels_clear_their_arcs_across_angles(param, angle):
    """FR-18, FR-28: the same at the Side tab's whole view for seat and head angles of 60 to
    85 degrees, and on page 2 (printed size) each label's box lies beside its arc, touching
    neither the arc nor any other line."""
    values = {**defaults(), param: angle}
    if param == "seat_angle" and angle == 60.0:
        # the default's second seat stay bend (380 mm) is too near the end of the shorter chord
        values["seat_stay_bend2_pos"] = 350.0
    frame = frame_of(values)
    view = tab_views(frame, values)["side"]
    for text, tag, far, own in _angle_gaps(view, px_per_mm(view)):
        assert far >= 2.0, (param, angle, text, tag, far)
        assert own > 0.0, (param, angle, text, tag, own)
    for text, tag, far, own in _angle_gaps(page2_view(frame, values), 1.0, enlarge=False):
        assert far > 0.0 and own > 0.0, (param, angle, text, tag, far, own)


def _tire_segments(view):
    """Every segment of the tire's lines (groups RefTire and RefTireSection) of `view`."""
    from fit import _segments

    out = []
    for item in view.items:
        if isinstance(item, Marked):
            if item.tag.startswith("RefTire"):
                out += _segments(item.items)
            else:
                out += _tire_segments(item)
    return out


@pytest.mark.parametrize("name", TIRE_CASES)
def test_side_labels_clear_of_the_tire_lines_at_fit(name):
    """FR-28, FR-18a: at the Side tab's whole view every label, enlarged to 9 px, is at least
    2 screen px from every line of the tire (the arcs, and the section in the seat stay view)."""
    view = tab_views(*solved(name))["side"]
    k = px_per_mm(view)
    segments = _tire_segments(view)
    assert segments
    near = [(t.text, round(clearance(enlarged(t, k), s) * k, 2)) for t in texts(view)
            for s in segments if clearance(enlarged(t, k), s) * k < 2.0]
    assert near == []


def test_the_along_labels_gate_counts_the_tire_section_as_an_obstacle():
    """FR-28: near_lines, the gate of every along-view label, takes the tire section's circle as
    a line: a label put on it is reported, one far from it is not."""
    values = {**defaults(), "rear_tire_width": 130.0}
    view = tab_views(frame_of(values), values)["side"]
    along = next(m for m in view.items if isinstance(m, Marked) and m.tag == "seatstayalong")
    circle = next(i for m in along.items if isinstance(m, Marked) and m.tag == "RefTireSection"
                  for i in m.items if isinstance(i, Circle))
    k = px_per_mm(view)
    on_it = Text((circle.center[0] + circle.r, circle.center[1]), "x")
    far = Text((circle.center[0] + circle.r + 500.0, circle.center[1] + 500.0), "y")
    probe = View("side", [Marked("seatstayalong", [Marked("RefTireSection", [circle]),
                                                    Marked("Dim", [on_it, far])])])
    assert {n[0] for n in near_lines(probe, k, r"^seatstayalong$")} == {"x"}
