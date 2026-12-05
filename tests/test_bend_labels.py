# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""One label per bend in the bend-plane views (PRD FR-19, FR-18, FR-28).

A bent stay's bend-plane views state each bend's radius and turn as one label beside its own
bend point, not as lines stacked under the view. The labels are held clear of each other, of
the plane's heading and of the lines, at true size and at the scale the whole-drawing view
shows them on screen (tests/fit.py). Labels are matched to bends by where they stand (the
bend point they are nearest), not by their wording, which two bends may share.
"""

import math
import re

import pdf_tools
import pytest
from fit import BENT, CASES, frame_of, label_overlaps, near_lines, rear_of, texts
from test_curve_drawing import _all_segments
from test_strip_label import clearance

from sabcad.drawing.bends import bend_rows
from sabcad.drawing.primitives import Marked, text_box

AT_FIT = 0.60  # px/mm: just below the worst whole-view scale expected for a tab holding bend-plane views
STAY_VIEWS = {"chainstay_true": "chainstay_l", "seatstay_true": "seat_stay_l"}
BEND_LABEL = r"^Note.*Bend\d*$"
WORDING = r"R[\d.]+mm, (turn [\d.]+°|straight on)"


def _groups(items):
    for it in items:
        if isinstance(it, Marked):
            yield it
            yield from _groups(it.items)


def has_bends(values) -> bool:
    return any(t.bends for t in frame_of(values).tubes)


BENDING = [n for n in CASES if has_bends(CASES[n])]


def bend_plane_views(name):
    """The true-length views of the stays of case `name` that have bend-plane views, each with
    its tube's name."""
    values = CASES[name]
    bent = {t.name for t in frame_of(values).tubes if t.bends}
    return [(v, STAY_VIEWS[v.name]) for v in rear_of(values)
            if v.name in STAY_VIEWS and STAY_VIEWS[v.name] in bent]


def wording(row) -> str:
    return f"R{row.radius:.1f}mm, " + ("straight on" if row.turn is None else f"turn {row.turn:.1f}°")


def bends_in(values, tube):
    return [(r.point, r) for r in bend_rows(frame_of(values)) if r.tube == tube
            and isinstance(r.point, int)]


def placed(name):
    """For each bend-plane view of case `name`, (view, [(bend row, [its labels])]): every bend
    label given to the bend point it is nearest (the view's origin is the start of its chord
    line). A tube's bends here share one plane."""
    values, out = CASES[name], []
    for view, tube in bend_plane_views(name):
        rows = dict(bends_in(values, tube))
        groups = {g.tag: g for g in _groups(view.items)}
        got = {k: [] for k in rows}
        for tag, group in groups.items():
            if not re.match(BEND_LABEL, tag):
                continue
            suffix = tag.removeprefix("Note").split("Bend", 1)[1]
            chord = next(g for t, g in groups.items() if re.fullmatch(f"Centre.*BendChord{suffix}", t))
            ox, oy = chord.items[0].a
            for t in group.items:
                k = min(rows, key=lambda k: math.dist(t.at, (ox + rows[k].pos, oy + rows[k].offset)))
                got[k].append(t)
        out.append((view, [(rows[k], got[k]) for k in rows]))
    return out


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
    """FR-19: each bend's radius and turn is one label beside its own bend point: nearest it,
    with its wording, and no other bend label there."""
    for view, per_bend in placed(name):
        assert not any(t.text.startswith("Bend ") for t in texts(view))
        for row, labels in per_bend:
            assert [t.text for t in labels] == [wording(row)], (view.name, row.point)


@pytest.mark.parametrize("name", BENDING)
def test_bend_labels_clear_when_enlarged(name):
    """FR-28: at 0.60 px/mm (just below the worst whole-view scale expected for a tab holding
    bend-plane views, about 0.64: the Chainstays tab, and the Seat stays tab for B wrap) no
    bend label overlaps another label of its view, the plane's heading included. Task 3 checks
    each tab at its real scale."""
    for view, _ in bend_plane_views(name):
        bad = [p for p in label_overlaps(view, k=AT_FIT) if any(re.fullmatch(WORDING, s) for s in p)]
        assert bad == [], (view.name, bad)


@pytest.mark.parametrize("name", BENDING)
def test_bend_labels_clear_of_lines_when_enlarged(name):
    """FR-18, FR-28: at 0.60 px/mm every bend label's ink is at least 2 screen px from every
    line and arc of its view."""
    for view, _ in bend_plane_views(name):
        assert near_lines(view, AT_FIT, BEND_LABEL) == [], view.name


@pytest.mark.parametrize("name", BENDING)
def test_bend_labels_clear_at_true_size(name):
    """FR-18: at true size (print scale) no bend label overlaps another label of its view, and
    its box is at least 0.5 mm from every line and arc of the view (the rule of
    tests/test_strip_label.py)."""
    for view, _ in bend_plane_views(name):
        lines = _all_segments(view.items)
        labels = texts(view)
        for t in (t for t in labels if re.fullmatch(WORDING, t.text)):
            box = text_box(t)
            assert all(clearance(box, seg) >= 0.5 for seg in lines), (view.name, t.text)
            assert not any(pdf_tools.overlap(box, text_box(o)) for o in labels if o is not t), \
                (view.name, t.text)
