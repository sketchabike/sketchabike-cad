# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each screen tab shows, and that their labels are clear at the whole-drawing
view (PRD FR-28; the estimate of tests/fit.py, the browser tests being the gate)."""

import pytest
from test_strip_label import clearance
from fit import (B_BENDS, CASES, enlarged, frame_of, label_overlaps, margin_of, near_lines,
                 px_per_mm, texts)

from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.primitives import Circle, Marked, Text, View
from sabcad.drawing.compose import TAB_GAP, tab_views
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views
from sabcad.params import defaults

CASES_PLUS = {**CASES,
              "B butted ss_overlap 13": {**defaults(), **B_BENDS, "ss_top_style": "butted",
                                         "ss_overlap": 13.0}}


# A tall front end makes a large drawing, whose Side tab scale (0.30 px/mm) is below that of every
# case of tests/fit.py: the tire's arcs must clear the labels there too. (Its stations' labels in
# the along view overlap at that scale, which is not the tire's: the other label gates do not
# run it.)
TIRE_CASES = {**CASES_PLUS, "tall front end": {**defaults(), "fork_length": 600.0,
                                               "head_tube_length": 300.0}}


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
