# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The along views' station rows stagger at the label size the tab shows them at (PRD FR-19a,
FR-28): a row whose label would come within 2 screen px of an earlier row's moves out in whole
ALONG_STEP steps, on the tabs only; where labels fit, nothing moves."""

import math
from dataclasses import replace

import pytest
from test_strip_label import clearance
from fit import CASES, MIN_PX, frame_of, label_overlaps, px_per_mm, uncentered
from test_tabs_fit import CASES_PLUS

from sabcad.drawing import compose
from sabcad.drawing.along import ALONG_STEP, _clear_of, chainstay_along, seat_stay_along
from sabcad.drawing.compose import TAB_GAP, _rear, page2_view, tab_views
from sabcad.drawing.primitives import TEXT_SIZE, Line, Marked, Text, text_box
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views

ROW = ("Station", "Length")


def _built(name):
    values = CASES_PLUS[name]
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
        return [i for i in uncentered(items) if i.tag not in _rows(items)]

    assert len(tab.items) == len(base.items) and rest(tab.items) == rest(base.items)
    # the side view's own items, but for its dimension groups, whose labels the tab places for its
    # scale (FR-28); they keep their tags and their order
    own = tabs["side"].items[:len(side.items)]
    assert [i.tag for i in own] == [i.tag for i in side.items]
    assert [i for i in own if not i.tag.startswith("Dim")] == [
        i for i in side.items if not i.tag.startswith("Dim")]
    assert label_overlaps(tabs["side"], px_per_mm(tabs["side"])) == []
    rear = {v.name: v for v in _rear(frame, values)}
    want = combine_views([rear["dropout_side"], _chainstay(frame, side, values),
                          rear["chainstay_true"]], gap=TAB_GAP)
    assert uncentered(tabs["chainstays"].items) == uncentered(want.items)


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
    assert uncentered(tabs["side"].items[-1].items) == uncentered(want.items)
    rear = {v.name: v for v in _rear(frame, values)}
    want = combine_views([rear["dropout_side"], _chainstay(frame, side, values),
                          rear["chainstay_true"]], gap=TAB_GAP)
    assert uncentered(tabs["chainstays"].items) == uncentered(want.items)


def test_converges():
    """FR-28: the tall design's tabs settle within the pass limit."""
    frame, values, _ = _built("tall")
    assert set(tab_views(frame, values)) == {"side", "chainstays", "seatstays"}


def _spy_layings(monkeypatch, tab, group, scales):
    """Run `_settled` for `tab` with the scale of its n-th laying (n from 0) `scales(n)`: the
    layings (size, shown, view, scale) and the view `_settled` returned, in a pair."""
    real, shown_scale, layings, result = compose.whole_view_scale, {}, [], []
    real_settled = compose._settled

    def fake(view, pane=compose.PANE):
        return shown_scale[id(view)] if id(view) in shown_scale else real(view, pane)

    def spy(name, lay):
        def counted(size, shown):
            view = lay(size, shown)
            if name == tab:
                shown_scale[id(view)] = scales(len(layings))
                layings.append((size, shown, view, shown_scale[id(view)]))
            return view

        out = real_settled(name, counted)
        if name == tab:
            result.append(out[0])
        return out

    monkeypatch.setattr(compose, "whole_view_scale", fake)
    monkeypatch.setattr(compose, "_settled", spy)
    return layings, result


def _wanted(scale):
    return max(compose.ALONG_LABEL_SIZE, compose.LABEL_MIN_PX / scale)


@pytest.mark.parametrize("tab, group", [("Side", "seatstayalong"), ("Chainstays", "chainstayalong")])
def test_not_settling_shows_the_larger_laying(monkeypatch, tab, group):
    """FR-28: a tab whose labels do not settle is never an error. Its scale halving on every
    laying: the last laying is shown (none was laid out at a size its scale shows). Its scale
    alternating between two values so its layings repeat: the laying whose along-view labels
    were laid out no smaller than its own scale shows them, with the least excess, is shown."""
    frame, values, _ = _built("tall")
    layings, result = _spy_layings(monkeypatch, tab, group, lambda n: 0.1 * 0.5 ** n)
    assert set(tab_views(frame, values)) == {"side", "chainstays", "seatstays"}
    assert len(layings) == compose._PASSES + 1
    assert all(size < _wanted(scale) for size, shown, _, scale in layings[1:])
    assert result[0] is layings[-1][2]

    layings, result = _spy_layings(monkeypatch, tab, group, lambda n: (0.20, 0.12)[n % 2])
    assert set(tab_views(frame, values)) == {"side", "chainstays", "seatstays"}
    assert len(layings) == 4  # the fourth repeats the second: the search stops
    larger = [i for i, (size, shown, _, scale) in enumerate(layings)
              if shown is not None and size >= _wanted(scale)]
    assert larger == [2]  # the only laying made for a shown size and no smaller than shown
    assert result[0] is layings[2][2]


def test_settles_within_the_shown_tolerance(monkeypatch):
    """FR-28: `_settled` stops at the first laying whose labels are laid out within
    SHOWN_TOLERANCE_PX of the sizes its own scale shows them at, though its scale alternates
    about its limit and never repeats exactly."""
    scales = [0.2 + 0.1 * (-0.2) ** n for n in range(8)]  # 0.30, 0.18, 0.204, 0.1992, 0.20032, ..
    layings = []

    def lay(size, shown):
        layings.append((size, shown))
        return scales[len(layings) - 1]

    monkeypatch.setattr(compose, "whole_view_scale", lambda scale: scale)
    view, scale = compose._settled("Side", lay)
    # laying 4 (scale 0.20032, laid for 0.1992's size) is 0.05 px off; laying 5 is 0.017 px off
    assert len(layings) == 6
    assert view == scale == scales[5]
    size, shown = layings[5]
    assert abs(_wanted(scale) - size) * scale <= compose.SHOWN_TOLERANCE_PX
    assert abs(max(compose.TEXT_SIZE, compose.LABEL_MIN_PX / scale) - shown) * scale \
        <= compose.SHOWN_TOLERANCE_PX
    size4, shown4 = layings[4]
    assert abs(_wanted(scales[4]) - size4) * scales[4] > compose.SHOWN_TOLERANCE_PX


def _inline_rows(items):
    """The along view's rows whose label is set in line with its dimension line (beyond an end):
    the station and length rows and the far spacing; each as (its dimension line, its label)."""
    out = []
    for row in items:
        if isinstance(row, Marked) and row.tag.split("Along")[-1].startswith((*ROW, "SpacingFar")):
            line, label = row.items[2], row.items[-1]
            assert isinstance(line, Line) and isinstance(label, Text)
            out.append((line, label))
    return out


@pytest.mark.parametrize("name", CASES_PLUS)
@pytest.mark.parametrize("tab", ["side", "chainstays"])
def test_inline_labels_centered_on_tabs(name, tab):
    """FR-19a: on the tabs an in-line station or length label's middle, as the screen shows it (its full
    text box at the shown size), is on its dimension line (within 0.1 px)."""
    frame, values, _ = _built(name)
    view = tab_views(frame, values)[tab]
    k = px_per_mm(view)
    group = view.items[-1] if tab == "side" else view.items[1]
    rows = _inline_rows(group.items)
    assert len(rows) >= 3
    for line, label in rows:
        box = text_box(replace(label, size=max(label.size, MIN_PX / k)))
        mid = (sum(p[0] for p in box) / 4, sum(p[1] for p in box) / 4)
        u = (line.b[0] - line.a[0], line.b[1] - line.a[1])
        norm = math.hypot(*u)
        off = abs((mid[0] - line.a[0]) * u[1] - (mid[1] - line.a[1]) * u[0]) / norm
        assert off * k <= 0.1, (label.text, off * k)


def _row_lines(items):
    """{in-line row tag: its lines (dimension, extension, ticks)} among the along view's `items`."""
    return {row.tag: [i for i in row.items if isinstance(i, Line)] for row in items
            if isinstance(row, Marked)
            and row.tag.split("Along")[-1].startswith((*ROW, "SpacingFar"))}


@pytest.mark.parametrize("name", CASES_PLUS)
@pytest.mark.parametrize("tab", ["side", "chainstays"])
def test_inline_labels_clear_other_rows_lines_on_tabs(name, tab):
    """FR-19a, FR-28: on the tabs an in-line label, centered at the size the tab shows it, is
    at least 2 screen px from every line of every other row."""
    frame, values, _ = _built(name)
    view = tab_views(frame, values)[tab]
    k = px_per_mm(view)
    group = (view.items[-1] if tab == "side" else view.items[1]).items
    lines = _row_lines(group)
    for row in group:
        if row.tag not in lines:
            continue
        label = row.items[-1]
        box = text_box(replace(label, size=max(label.size, MIN_PX / k)))
        for tag, segs in lines.items():
            for seg in segs if tag != row.tag else []:
                gap = clearance(box, (seg.a, seg.b)) * k
                assert gap >= 2.0 - 1e-6, (row.tag, label.text, tag, gap)


@pytest.mark.parametrize("px, clear", [(2.5, True), (1.5, False)])
def test_row_clearance_is_measured_at_the_shown_size(px, clear):
    """FR-28: a row's in-line label is judged at the size the tab shows it (9 px over the scale),
    not at the larger printed size a tab above 0.55 px/mm lays the rows out for: at 0.61 px/mm the
    label is 14.7 mm tall, and a line 2.5 px above its top is clear."""
    k = 0.61
    shown = MIN_PX / k
    label = Text((0.0, 0.0), "250.0mm", size=TEXT_SIZE)
    top = shown + px / k
    assert _clear_of(label, shown, [((-50.0, top), (150.0, top))]) is clear
