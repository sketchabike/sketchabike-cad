# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each screen tab shows, and that their labels are clear at the whole-drawing
view (PRD FR-28; the estimate of tests/fit.py, the browser tests being the gate)."""

import pytest
from fit import B_BENDS, CASES, frame_of, label_overlaps, near_lines, px_per_mm

from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.compose import TAB_GAP, tab_views
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views
from sabcad.params import defaults

CASES_PLUS = {**CASES,
              "B butted ss_overlap 13": {**defaults(), **B_BENDS, "ss_top_style": "butted",
                                         "ss_overlap": 13.0}}


def solved(name):
    values = CASES_PLUS[name]
    return frame_of(values), values


def rear_args(values):
    return dict(rear_old=values["rear_old"], dropout_thickness=values["dropout_thickness"],
                bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"])


@pytest.mark.parametrize("name", ["defaults", "B wraparound"])
def test_tabs_hold_their_views(name):
    """FR-28: Side = the side view and the seat stay view; Chainstays = the dropout view, the
    chainstay view and chainstay_true, left to right; Seat stays = seat_stay_true (the wrap's
    second row below)."""
    frame, values = solved(name)
    views = tab_views(frame, values)
    assert list(views) == ["side", "chainstays", "seatstays"]
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    assert views["side"].items[:len(side.items)] == side.items
    (extra,) = views["side"].items[len(side.items):]
    assert extra.tag == "seatstayalong"
    rear = {v.name: v for v in rear_views(
        frame, **rear_args(values), ss_top_style=values["ss_top_style"],
        ss_cap_angle=values["ss_cap_angle"], rear_dropout=values["rear_dropout"])}
    assert [m.tag for m in views["chainstays"].items] == ["dropoutside", "chainstayalong",
                                                          "chainstaytrue"]
    want = combine_views([rear["dropout_side"], chainstay_along(frame, side, **rear_args(values)),
                          rear["chainstay_true"]], gap=TAB_GAP)
    assert views["chainstays"] == want
    assert views["seatstays"] == combine_views([rear["seat_stay_true"]],
                                               below=second_row(frame), gap=TAB_GAP)
    assert extra.items == tuple(seat_stay_along(frame, side).items)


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
