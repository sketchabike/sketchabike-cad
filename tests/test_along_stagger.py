# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The along views' station rows stagger at the label size the tab shows them at (PRD FR-19a,
FR-28): a row whose label would come within 2 screen px of an earlier row's moves out in whole
ALONG_STEP steps, on the tabs only; where labels fit, nothing moves."""

import math

import pytest
from fit import CASES, frame_of, label_overlaps, px_per_mm

from sabcad.drawing import compose
from sabcad.drawing.along import ALONG_STEP, chainstay_along, seat_stay_along
from sabcad.drawing.compose import TAB_GAP, _rear, page2_view, tab_views
from sabcad.drawing.primitives import Line, Marked
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views

ROW = ("Station", "Length")


def _built(name):
    values = CASES[name]
    frame = frame_of(values)
    return frame, values, side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)


def _chainstay(frame, side, values):
    return chainstay_along(frame, side, rear_old=values["rear_old"],
                           dropout_thickness=values["dropout_thickness"],
                           bb_shell_od=values["bb_shell_od"],
                           bb_shell_width=values["bb_shell_width"], tire=values, dropouts=values)


def _rows(items):
    """{row tag: its dimension line's distance from its extension line's start} for the station
    and length rows among `items`."""
    out = {}
    for row in items:
        if isinstance(row, Marked) and row.tag.split("Along")[-1].startswith(ROW):
            ext, _, dim = row.items[:3]
            assert isinstance(ext, Line) and isinstance(dim, Line)
            out[row.tag] = math.dist(ext.a, dim.a)
    return out


def _moves(base, tab):
    """The steps each row of `tab` is out from `base`'s, each a whole number, never negative."""
    assert base.keys() == tab.keys() and len(base) >= 2
    moved = {}
    for tag, level in tab.items():
        steps = (level - base[tag]) / ALONG_STEP
        assert steps >= -1e-9 and abs(steps - round(steps)) < 1e-9, (tag, steps)
        moved[tag] = round(steps)
    return moved


@pytest.mark.parametrize("tab", ["side", "chainstays"])
def test_tall_tab_stations_clear(tab):
    """FR-28: at the tall design's Side and Chainstays tabs no two enlarged labels overlap."""
    frame, values, _ = _built("tall")
    view = tab_views(frame, values)[tab]
    assert label_overlaps(view, px_per_mm(view)) == []


def test_rows_move_in_steps():
    """FR-28: each row of the tall Side tab's seat stay view is the base's, or a whole number of
    ALONG_STEPs further out, never nearer; and some row has moved."""
    frame, values, side = _built("tall")
    base = _rows(seat_stay_along(frame, side, tire=values, dropouts=values).items)
    tab = _rows(tab_views(frame, values)["side"].items[-1].items)
    assert any(_moves(base, tab).values())


def test_chainstay_rows_move_in_steps():
    """FR-28: each row of the tall Chainstays tab's chainstay view is the base's, or a whole
    number of ALONG_STEPs further out; its labels clear."""
    frame, values, side = _built("tall")
    base = _rows(_chainstay(frame, side, values).items)
    view = tab_views(frame, values)["chainstays"]
    _moves(base, _rows(view.items[1].items))
    assert label_overlaps(view, px_per_mm(view)) == []


# At the base, the first two designs' station labels were 0.61 px apart at the Side tab: under the
# 2 px that counts as touching (FR-19a), so "380.0mm" moves out one step there. The third's Side
# tab scale is lowered, to 0.44 px/mm, by the dimension labels that are set outside their lines
# (FR-28, clear_labels), which enlarges the station labels enough to move the same rows.
NAMED = ["B hellenic", "tire 130 hellenic", "wrap above top tube"]


@pytest.mark.parametrize("name", NAMED)
def test_named_designs_move_only_their_station_rows(name):
    """FR-19a, FR-28: the Side tab of a design whose labels were nearer than 2 px differs from
    the default layout only in the seat stay view's station rows, each out a whole number of
    ALONG_STEPs, and its labels clear; its other tabs and page 2 are the base's."""
    frame, values, side = _built(name)
    tabs = tab_views(frame, values)
    base = seat_stay_along(frame, side, tire=values, dropouts=values)
    tab = tabs["side"].items[-1]
    assert _moves(_rows(base.items), _rows(tab.items)) == {
        "DimSeatStayAlongStation1": 0, "DimSeatStayAlongStation2": 1, "DimSeatStayAlongLength": 2}

    def rest(items):
        return [i for i in items if i.tag not in _rows(items)]

    assert len(tab.items) == len(base.items) and rest(tab.items) == rest(base.items)
    # the side view's own items, but for its dimension groups, whose labels the tab places for its
    # scale (FR-28); they keep their tags and their order
    own = tabs["side"].items[:len(side.items)]
    assert [i.tag for i in own] == [i.tag for i in side.items]
    assert [i for i in own if not i.tag.startswith("Dim")] == [
        i for i in side.items if not i.tag.startswith("Dim")]
    assert label_overlaps(tabs["side"], px_per_mm(tabs["side"])) == []
    rear = {v.name: v for v in _rear(frame, values)}
    assert tabs["chainstays"] == combine_views(
        [rear["dropout_side"], _chainstay(frame, side, values), rear["chainstay_true"]],
        gap=TAB_GAP)


@pytest.mark.parametrize("name", CASES)
def test_page_2_unchanged(name):
    """FR-17, FR-28: page 2 keeps the printed size: its along views are the default layout."""
    frame, values, _ = _built(name)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], tire=values, dropouts=values)
    want = [*side.items,
            Marked("seatstayalong", seat_stay_along(frame, side, tire=values,
                                                    dropouts=values).items),
            Marked("chainstayalong", _chainstay(frame, side, values).items)]
    assert page2_view(frame, values).items == want


@pytest.mark.parametrize("name", [n for n in CASES if n != "tall" and n not in NAMED])
def test_unchanged_when_clear(name):
    """FR-28: where the labels already fit, the tabs' along views are the default layout."""
    frame, values, side = _built(name)
    tabs = tab_views(frame, values)
    want = seat_stay_along(frame, side, tire=values, dropouts=values)
    assert tabs["side"].items[-1].items == tuple(want.items)
    rear = {v.name: v for v in _rear(frame, values)}
    assert tabs["chainstays"] == combine_views([rear["dropout_side"], _chainstay(frame, side, values),
                                                rear["chainstay_true"]], gap=TAB_GAP)


def test_converges():
    """FR-28: the tall design's tabs settle within the pass limit."""
    frame, values, _ = _built("tall")
    assert set(tab_views(frame, values)) == {"side", "chainstays", "seatstays"}


@pytest.mark.parametrize("tab, group", [("Side", "seatstayalong"), ("Chainstays", "chainstayalong")])
def test_not_settling_raises(monkeypatch, tab, group):
    """FR-28: a scale that keeps shrinking as the rows are re-laid is an error naming the tab,
    not a silent result."""
    frame, values, _ = _built("tall")
    real, scale = compose.whole_view_scale, [0.1]

    def shrinking(view, pane=compose.PANE):
        if any(isinstance(i, Marked) and i.tag == group for i in view.items):
            scale[0] *= 0.5
            return scale[0]
        return real(view, pane)

    monkeypatch.setattr(compose, "whole_view_scale", shrinking)
    with pytest.raises(RuntimeError, match=tab):
        tab_views(frame, values)
