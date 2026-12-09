# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each screen tab shows, and that their labels are clear at the whole-drawing
view (PRD FR-28; the estimate of tests/fit.py, the browser tests being the gate)."""

import math

import pytest
from test_cli import HUGE, HW1
from test_strip_label import clearance
from fit import (B_BENDS, uncentered, _segments, CASES, enlarged, frame_of, label_overlaps, margin_of, near_lines,
                 px_per_mm, texts)

from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.primitives import Arc, Circle, Marked, Text, View, text_box
from sabcad.drawing.clearance import clear_labels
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
    # the side view's own items, but for its dimension groups (the tab places their labels for
    # its scale, FR-28): the same groups in the same order, the others as they are
    tab_side = views["side"].items[:len(side.items)]
    assert [getattr(i, "tag", None) for i in tab_side] == [getattr(i, "tag", None) for i in side.items]
    assert [a for a, b in zip(tab_side, side.items) if not getattr(a, "tag", "").startswith("Dim")] \
        == [b for b in side.items if not getattr(b, "tag", "").startswith("Dim")]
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
    assert uncentered(views["chainstays"].items) == uncentered(want.items)
    assert views["seatstays"] == combine_views([rear["seat_stay_true"]],
                                               below=second_row(frame), gap=TAB_GAP)
    assert uncentered(extra.items) == uncentered(
        seat_stay_along(frame, side, tire=values, dropouts=values).items)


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
        assert own >= 2.0, (text, tag, own)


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
        assert own >= 2.0, (param, angle, text, tag, own)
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


SIDE_DIMS = ("DimTopTube", "DimSeatTube", "DimHeadTube", "DimFork", "DimRake", "DimChainstay",
             "DimBbDrop", "DimSeatAngle", "DimHeadAngle", "DimStack", "DimReach", "DimWheelbase")


def _no_descenders_lift(box, text):
    if set(text) & set("gjpqy,;()[]{}|_@"):
        return box
    lift = [(box[3][0] - box[0][0]) * 0.2, (box[3][1] - box[0][1]) * 0.2]
    return [(box[0][0] + lift[0], box[0][1] + lift[1]), (box[1][0] + lift[0], box[1][1] + lift[1]),
            *box[2:]]


def _label_line_gaps(view, k):
    """(tag, label text, the tag of the group the line is in or "own", gap in px) for every side
    view dimension label of `view` at `k` px/mm (enlarged as near_lines does, digits lifted) and
    every line segment of the view within 3 px of it."""
    groups = [(i.tag, i) for i in view.items if isinstance(i, Marked)]
    for tag, group in groups:
        if tag not in SIDE_DIMS:
            continue
        [label] = texts(group)
        box = _no_descenders_lift(enlarged(label, k), label.text)
        xs, ys = zip(*box)
        for other, item in groups:
            for seg in _segments([item]):
                if (max(seg[0][0], seg[1][0]) < min(xs) - 3 / k or min(seg[0][0], seg[1][0]) > max(xs) + 3 / k
                        or max(seg[0][1], seg[1][1]) < min(ys) - 3 / k
                        or min(seg[0][1], seg[1][1]) > max(ys) + 3 / k):
                    continue
                yield tag, label.text, "own" if other == tag else other, clearance(box, seg) * k


@pytest.mark.parametrize("name", CASES_PLUS)
def test_side_tab_labels_clear_every_line(name):
    """FR-28: on the Side tab at its whole-drawing scale, no line crosses any label and every
    label is at least 2 px from every line, its own group's included."""
    frame, values = solved(name)
    view = tab_views(frame, values)["side"]
    k = px_per_mm(view)
    bad = [(tag, text, other, round(gap, 2)) for tag, text, other, gap in _label_line_gaps(view, k)
           if gap < 2.0]
    assert not bad, bad


@pytest.mark.parametrize("name", CASES_PLUS)
def test_side_tab_labels_a_label_height_apart(name):
    """FR-28: on the Side tab at its whole-drawing scale each side view dimension's label is at
    least one label height (its shown size) from every other label of the tab
    (the other dimensions' and the along view's), so two labels never read as one."""
    view = tab_views(*solved(name))["side"]
    k = px_per_mm(view)
    boxes = [(g.tag if isinstance(g, Marked) else None, t, _no_descenders_lift(enlarged(t, k), t.text))
             for g in view.items for t in texts([g])]
    near = []
    for i, (tag, t, box) in enumerate(boxes):
        if tag not in SIDE_DIMS:
            continue
        space = max(t.size, 9.0 / k)
        for j, (other_tag, other, other_box) in enumerate(boxes):
            if i == j or (other_tag in SIDE_DIMS and j < i):
                continue
            gap = min(clearance(box, edge) for edge in zip(other_box, other_box[1:] + other_box[:1]))
            if gap < space - 1e-6:
                near.append((t.text, other.text, round(gap, 1), round(space, 1)))
    assert not near, near


@pytest.mark.parametrize("name", CASES_PLUS)
def test_side_tab_settles(name):
    """FR-28: the Side tab's labels are placed for the scale the tab is shown at: laying it out
    again at that scale moves nothing."""
    frame, values = solved(name)
    view = tab_views(frame, values)["side"]
    assert clear_labels(view.items, px_per_mm(view)) == view.items


def _printed_and_tab(name):
    frame, values = solved(name)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
    view = tab_views(frame, values)["side"]
    return side, view


@pytest.mark.parametrize("name", CASES_PLUS)
def test_only_unclear_labels_move_along_their_line(name):
    """FR-28: a label that is clear at its centered place (after the 2 px own-line move)
    stays centered on its dimension line; a moved one stays parallel to its line, on the same
    side, and either between the line's ends or past one end with the line drawn on under it; or
    the whole dimension has stepped away from the frame, a whole number of 2 px steps."""
    side, view = _printed_and_tab(name)
    printed = {i.tag: i for i in side.items if isinstance(i, Marked)}
    for tab in (i for i in view.items if isinstance(i, Marked) and i.tag in printed
                and i.tag in SIDE_DIMS and not i.tag.endswith("Angle")):
        base = printed[tab.tag]
        [b], [t] = texts(base), texts(tab)
        assert t.angle_deg == b.angle_deg and t.text == b.text, tab.tag
        a = math.radians(b.angle_deg)
        u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
        lines = [i for i in base.items if hasattr(i, "a") and abs(
            (i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9 and i.a != i.b]
        main = max(lines, key=lambda i: math.dist(i.a, i.b))
        mid = ((main.a[0] + main.b[0]) / 2, (main.a[1] + main.b[1]) / 2)

        def coords(p):
            return ((p[0] - mid[0]) * u[0] + (p[1] - mid[1]) * u[1],
                    (p[0] - mid[0]) * n[0] + (p[1] - mid[1]) * n[1])

        (bs, bn), (ts, tn) = coords(b.at), coords(t.at)
        tab_lines = [i for i in tab.items if hasattr(i, "a") and i.a != i.b and abs(
            (i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9]
        moved = coords(max(tab_lines, key=lambda i: math.dist(i.a, i.b)).a)[1] - coords(main.a)[1]
        if abs(moved) > 1e-6:
            # the whole dimension stepped away from the frame, in whole steps of 2 px (of the
            # scale the labels were placed for, which is the tab's within the settle's 1e-5)
            steps = abs(moved) * px_per_mm(view) / 2.0
            assert abs(steps - round(steps)) < 1e-4 and round(steps) <= 40, (tab.tag, steps)
            continue
        assert bn * tn > 0 and abs(tn) >= abs(bn) - 1e-9, (tab.tag, "same side, away from the line")
        if abs(ts) <= 1e-6:
            continue
        # moved along: the base label was not clear (2 px), and the new place is within the
        # line's ends or past one with the line covering the label
        half = text_width_shown(t, px_per_mm(view)) / 2
        ends = sorted(coords(p)[0] for p in (main.a, main.b))
        if ends[0] + half - 1e-6 <= ts <= ends[1] - half + 1e-6:
            continue
        covering = [i for i in tab.items if hasattr(i, "a")
                    and abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9
                    and abs(coords(i.a)[1]) < 1e-6]
        span = sorted(x for i in covering for x in (coords(i.a)[0], coords(i.b)[0]))
        assert span[0] - 1e-6 <= ts - half and ts + half <= span[-1] + 1e-6, (tab.tag, ts, span)


def text_width_shown(t, k):
    from sabcad.drawing.primitives import text_width
    return text_width(t.text, max(t.size, 9.0 / k))


def test_printed_pages_unchanged():
    """Screen only: side_view, page2_view, page3_views and the PDF are what the base commit's
    pinned data says, for every design (the existing pinned-data tests must pass with no
    re-recording; this test names the guarantee): placing the Side tab's labels leaves the
    printed side view, as side_view makes it, as it is."""
    for name in ("defaults", "tall"):
        frame, values = solved(name)
        before = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
        tab_views(frame, values)
        assert side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values) == before
        assert page2_view(frame, values).items[:len(before.items)] == before.items


def _side_of(group, label, base_u_n=None):
    """(the signed distance of `label` from the group's dimension line along the line's normal,
    the sign of the side its extension lines go to) for a length dimension group."""
    a = math.radians(label.angle_deg)
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    lines = [i for i in group.items if hasattr(i, "a") and i.a != i.b]
    main = max((i for i in lines if abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9),
               key=lambda i: math.dist(i.a, i.b))
    ext = [i for i in lines if abs((i.b[0] - i.a[0]) * u[0] + (i.b[1] - i.a[1]) * u[1]) < 1e-9]
    outer = 0.0
    if ext:
        e = ext[0]
        outer = 1.0 if (e.b[0] - e.a[0]) * n[0] + (e.b[1] - e.a[1]) * n[1] > 0 else -1.0
    mid = ((main.a[0] + main.b[0]) / 2, (main.a[1] + main.b[1]) / 2)
    return (label.at[0] - mid[0]) * n[0] + (label.at[1] - mid[1]) * n[1], outer


@pytest.mark.parametrize("name", CASES_PLUS)
def test_a_moved_label_is_never_newly_on_the_frame_side(name):
    """FR-28: a label on the Side tab is on the side of its dimension line it is on in the side
    view, or, if its dimension has stepped out, on the far side of the line, away from the frame:
    never newly on the frame side."""
    side, view = _printed_and_tab(name)
    printed = {i.tag: i for i in side.items if isinstance(i, Marked)}
    for tab in (i for i in view.items if isinstance(i, Marked) and i.tag in SIDE_DIMS
                and not i.tag.endswith("Angle")):
        [b], [t] = texts(printed[tab.tag]), texts(tab)
        before, outer = _side_of(printed[tab.tag], b)
        after, _ = _side_of(tab, t)
        assert before * after > 0 or (outer and after * outer > 0), (tab.tag, before, after, outer)


def test_a_stepped_dimension_keeps_its_lines_clear_of_the_labels():
    """FR-28: the lines a dimension gains by stepping out (its line, ticks and lengthened
    extension lines) are 2 px from every label that is placed or does not move: a fixed label put
    on the dimension line of the place the rake steps to is not crossed."""
    frame, values = solved("defaults")
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
    k = 0.4585
    stepped = next(i for i in clear_labels(side.items, k) if getattr(i, "tag", "") == "DimRake")
    label = texts(stepped)[0]
    a = math.radians(label.angle_deg)
    u = (math.cos(a), math.sin(a))
    ext = max((i for i in stepped.items if hasattr(i, "a") and i.a != i.b and abs(
        (i.b[0] - i.a[0]) * u[0] + (i.b[1] - i.a[1]) * u[1]) < 1e-9),
        key=lambda i: math.dist(i.a, i.b))  # its longest extension line, lengthened by the step
    printed = next(i for i in side.items if getattr(i, "tag", "") == "DimRake")
    fixed_ends = {p for i in printed.items if hasattr(i, "a") for p in (i.a, i.b)}
    far = ext.a if ext.b in fixed_ends else ext.b  # the end the step moved
    near = ext.b if far == ext.a else ext.a
    d = math.dist(far, near)
    at = (far[0] + 3.0 * (near[0] - far[0]) / d, far[1] + 3.0 * (near[1] - far[1]) / d)
    fixed = Marked("Note", [Text(at, "X")])  # on the lengthened part, 3 mm in from its tip
    items = [*side.items, fixed]
    again = next(i for i in clear_labels(items, k) if getattr(i, "tag", "") == "DimRake")
    box = _no_descenders_lift(enlarged(fixed.items[0], k), "X")
    gaps = [clearance(box, (i.a, i.b)) * k for i in again.items if hasattr(i, "a")]
    assert min(gaps) >= 2.0, min(gaps)


@pytest.mark.parametrize("name", CASES_PLUS)
def test_the_side_tab_labels_are_placed_for_the_scale_it_is_shown_at(name, monkeypatch):
    """FR-28: the scale the Side tab's labels were placed for is not more than 1e-5 (relative)
    below the scale it is shown at: no label is moved for a much smaller scale than the tab's."""
    from sabcad.drawing import compose

    placed = []
    real = compose.clear_labels
    monkeypatch.setattr(compose, "clear_labels", lambda items, scale: (placed.append(scale),
                                                                      real(items, scale))[1])
    frame, values = solved(name)
    view = tab_views(frame, values)["side"]
    shown = px_per_mm(view)
    assert placed[-1] >= shown * (1 - 1e-5) and placed[-1] <= shown * (1 + 1e-9), (placed[-1], shown)


_TOWARD_HUGE = ("seat_tube_length", "top_tube_length", "chainstay_length", "fork_length",
                "head_tube_length", "head_angle")


def _toward_huge(t):
    """HW1 moved the fraction `t` of the way to HUGE (tests/test_cli.py) in the lengths and angle
    HUGE changes."""
    base = HW1["values"]
    return dict(base, **{k: base[k] + t * (HUGE[k] - base[k]) for k in _TOWARD_HUGE})


@pytest.mark.parametrize("values", [HUGE] + [_toward_huge(t) for t in (0.5, 0.6, 0.7, 0.8, 0.9)],
                         ids=["HUGE", "t=0.5", "t=0.6", "t=0.7", "t=0.8", "t=0.9"])
def test_oversized_frames_lay_out(values):
    """FR-28: an oversized frame (labels enlarged to many mm, whose placement and along view
    settle slowly or not at all) is never an error on screen: tab_views returns the three tabs."""
    assert set(tab_views(frame_of(values), values)) == {"side", "chainstays", "seatstays"}


def _extended_pieces(group):
    """The pieces of `group`'s dimension line (its longest line along the label) that lie more
    than 0.5 mm beyond its outermost extension line, as segments. Every length dimension has a
    line along its label and two extension lines across it: a group without them fails loudly
    rather than being skipped."""
    [label] = texts(group)
    a = math.radians(label.angle_deg)
    u, n = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    lines = [i for i in group.items if not isinstance(i, (Text, Arc, Circle))
             and hasattr(i, "a") and math.dist(i.a, i.b) > 0]
    along = [i for i in lines if abs((i.b[0] - i.a[0]) * n[0] + (i.b[1] - i.a[1]) * n[1]) < 1e-9]
    across = [i for i in lines if abs((i.b[0] - i.a[0]) * u[0] + (i.b[1] - i.a[1]) * u[1]) < 1e-9]
    assert along and len(across) >= 2, (group.tag, len(along), len(across))
    main = max(along, key=lambda i: math.dist(i.a, i.b))
    pos = [i.a[0] * u[0] + i.a[1] * u[1] for i in across]
    low, high = min(pos), max(pos)
    out = []
    for end in (main.a, main.b):
        e = end[0] * u[0] + end[1] * u[1]
        for lim, beyond in ((high, e - high), (low, low - e)):
            if beyond > 0.5:
                out.append(((end[0] - (e - lim) * u[0], end[1] - (e - lim) * u[1]), end))
    return out


def _segment_gap(p, q):
    """The least distance between the segments `p` and `q` (0 where they cross, touch or
    overlap along a line), by geometry of its own."""
    def side(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def within(o, a, b):  # the point `o`, on the line through `a` and `b`, lies between them
        return min(a[0], b[0]) <= o[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= o[1] <= max(a[1], b[1])

    def to_segment(o, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = min(1.0, max(0.0, ((o[0] - a[0]) * dx + (o[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)))
        return math.dist(o, (a[0] + t * dx, a[1] + t * dy))

    d1, d2, d3, d4 = side(*p, q[0]), side(*p, q[1]), side(*q, p[0]), side(*q, p[1])
    if ((d1 > 0) != (d2 > 0) and d1 and d2 and (d3 > 0) != (d4 > 0) and d3 and d4) \
            or (d1 == 0 and within(q[0], *p)) or (d2 == 0 and within(q[1], *p)) \
            or (d3 == 0 and within(p[0], *q)) or (d4 == 0 and within(p[1], *q)):
        return 0.0
    return min(to_segment(p[0], *q), to_segment(p[1], *q), to_segment(q[0], *p), to_segment(q[1], *p))


@pytest.mark.parametrize("name", CASES_PLUS)
def test_extended_lines_clear_other_lines(name):
    """FR-28: on the Side tab at its whole-drawing scale, the piece of a length dimension's line
    drawn on beyond its outermost extension line is at least 2 px from every line of every other
    group of the tab (the tire's arcs excepted) and crosses none."""
    from sabcad.drawing.clearance import LENGTH_TAGS, TIRE_ARCS
    frame, values = solved(name)
    view = tab_views(frame, values)["side"]
    k = px_per_mm(view)
    groups = [i for i in view.items if isinstance(i, Marked)]
    assert {g.tag for g in groups} >= set(LENGTH_TAGS)
    found, bad = 0, []
    for g in groups:
        if g.tag not in LENGTH_TAGS:
            continue
        for piece in _extended_pieces(g):
            found += 1
            for o in groups:
                if o is g or o.tag == TIRE_ARCS:
                    continue
                for seg in _segments([o]):
                    gap = _segment_gap(piece, seg) * k
                    if gap < 2.0 - 1e-6:
                        bad.append((g.tag, o.tag, round(gap, 2)))
    if name == "defaults":
        assert found, "no extended piece found on the defaults"
    assert not bad, bad
