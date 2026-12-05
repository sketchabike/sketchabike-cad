# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""One label per bend in the bend-plane views (PRD FR-19, FR-18, FR-28).

A bent stay's bend-plane views state each bend's radius and turn as one label beside its own
bend point, not as lines stacked under the view. The labels are held clear of each other, and of
the lines, at the scale the whole-drawing view shows them on screen (tests/fit.py).
"""

import math
import re

import pytest
from fit import BENT, CASES, frame_of, label_overlaps, near_lines, rear_of, texts

from sabcad.drawing.bends import bend_rows
from sabcad.drawing.primitives import Marked

AT_FIT = 0.60  # px/mm: just below the worst whole-view scale expected for a tab holding bend-plane views
STAY_VIEWS = {"chainstay_true": "chainstay_l", "seatstay_true": "seat_stay_l"}
BEND_LABEL = r"^Note.*Bend\d*$"


def has_bends(values) -> bool:
    return any(t.bends for t in frame_of(values).tubes)


def bend_plane_views(name):
    """The true-length views of the stays of case `name` that have bend-plane views."""
    values = CASES[name]
    return [(v, STAY_VIEWS[v.name]) for v in rear_of(values)
            if v.name in STAY_VIEWS and any(t.bends for t in frame_of(values).tubes
                                           if t.name == STAY_VIEWS[v.name])]


def wording(row) -> str:
    return f"R{row.radius:.1f}mm, " + ("straight on" if row.turn is None else f"turn {row.turn:.1f}°")


def bends_in(values, tube):
    return [(r.point, r) for r in bend_rows(frame_of(values)) if r.tube == tube
            and isinstance(r.point, int)]


def _groups(items):
    for it in items:
        if isinstance(it, Marked):
            yield it
            yield from _groups(it.items)


BENDING = [n for n in CASES if has_bends(CASES[n])]


def test_estimator_agrees_with_the_browser_today():
    """FR-28: the estimate reproduces the at-fit results the browser tests give on today's Rear tab."""
    from sabcad.drawing.rear import second_row
    from sabcad.drawing.svg import combine_views
    from sabcad.params import defaults

    def rear_tab(values):
        return combine_views(rear_of(values), below=second_row(frame_of(values)))

    assert label_overlaps(rear_tab(CASES["defaults"])) == []
    assert label_overlaps(rear_tab({**defaults(), **BENT})) == []
    assert ("O.L.D. 135.0mm", "141.0mm") in label_overlaps(rear_tab(CASES["B"]))


@pytest.mark.parametrize("name", BENDING)
def test_one_label_per_bend(name):
    """FR-19: each bend's radius and turn is one label beside its own bend point."""
    values = CASES[name]
    for view, tube in bend_plane_views(name):
        labels = [t.text for t in texts(view)]
        assert not any(s.startswith("Bend ") for s in labels)
        for _, row in bends_in(values, tube):
            assert labels.count(wording(row)) == 1, (view.name, wording(row))


@pytest.mark.parametrize("name", BENDING)
def test_bend_labels_clear_when_enlarged(name):
    """FR-28: at 0.60 px/mm (just below the worst whole-view scale expected for a tab holding
    bend-plane views, about 0.64: the Chainstays tab, and the Seat stays tab for B wrap) no
    bend label overlaps another label of its view. Task 3 checks each tab at its real scale."""
    for view, tube in bend_plane_views(name):
        mine = {wording(r) for _, r in bends_in(CASES[name], tube)}
        bad = [p for p in label_overlaps(view, k=AT_FIT) if mine & set(p)]
        assert bad == [], (view.name, bad)


@pytest.mark.parametrize("name", BENDING)
def test_bend_labels_clear_of_lines_when_enlarged(name):
    """FR-18, FR-28: at 0.60 px/mm every bend label's ink is at least 2 screen px from every
    line and arc of its view."""
    for view, _ in bend_plane_views(name):
        assert near_lines(view, AT_FIT, BEND_LABEL) == [], view.name


@pytest.mark.parametrize("name", BENDING)
def test_each_bend_label_is_nearest_its_own_bend(name):
    """FR-19: a bend's label is nearer its own bend point than any other bend's of its plane:
    the label's anchor against the points (pos, offset) from the bend-plane view's origin (the
    start of its chord line)."""
    values = CASES[name]
    for view, tube in bend_plane_views(name):
        rows = dict(bends_in(values, tube))
        groups = {g.tag: g for g in _groups(view.items)}
        checked = 0
        for tag, group in groups.items():
            if not re.match(BEND_LABEL, tag):
                continue
            suffix = tag.removeprefix("Note").split("Bend", 1)[1]
            chord = next(g for t, g in groups.items() if re.fullmatch(f"Centre.*BendChord{suffix}", t))
            ox, oy = chord.items[0].a
            for t in group.items:
                own = next(r for r in rows.values() if wording(r) == t.text)
                peers = [r for r in rows.values() if r.plane == own.plane]
                near = min(peers, key=lambda r: math.dist(t.at, (ox + r.pos, oy + r.offset)))
                assert near is own, (view.name, t.text)
                checked += 1
        assert checked == len(rows)
