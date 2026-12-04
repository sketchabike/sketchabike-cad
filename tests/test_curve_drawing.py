# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Bent tubes in the drawings (PRD FR-18, FR-19, FR-21; curves plan, Task 4).

The oracles are independent of the drawing code: a bend's vertex and arc come from the nodes
and the bend inputs by the classical tangent-arc formulas written out here (the bend planes'
unit vectors from sabcad.curves.bend_axes, tested in Task 2), and a projected outline's
distance from its centre line is measured against a densely sampled centre line.
"""

import dataclasses
import json
import math
from pathlib import Path

import pytest

import pdf_tools
from pdf_tools import overlap
from test_taper_drawing import FIXTURE, _group, _rear, straight_dump

from sabcad.curves import bend_axes, path_of
from sabcad.drawing.primitives import Arc, Circle, Line, Marked, Polyline, Text, text_box
from sabcad.drawing.bends import bend_table_view
from sabcad.drawing.rear import rear_views
from sabcad.drawing.sheet import make_pdf, title_numbers
from sabcad.drawing.side import side_view
from sabcad.params import defaults
from sabcad.solve import solve
from sabcad.tapers import od_along

CS = dict(chainstay_bend1_pos=150.0, chainstay_bend1_offset=20.0, chainstay_bend1_plane=0.0,
          chainstay_bend1_radius=150.0)
CS2 = dict(CS, chainstay_bend2_pos=300.0, chainstay_bend2_offset=-12.0,
           chainstay_bend2_plane=90.0, chainstay_bend2_radius=120.0)
SS = dict(seat_stay_bend1_pos=250.0, seat_stay_bend1_offset=15.0, seat_stay_bend1_plane=0.0,
          seat_stay_bend1_radius=200.0)
BLADE = dict(fork_blade_bend1_pos=60.0, fork_blade_bend1_offset=12.0, fork_blade_bend1_plane=90.0,
             fork_blade_bend1_radius=150.0)
ALL = {**CS2, **SS, **BLADE}
# The controller's bent design (within the F3 limit): plan-plane chainstay, side-plane seat
# stay, a fork blade bend at 150 mm.
MIXED = dict(chainstay_bend1_offset=20.0, seat_stay_bend1_offset=12.0,
             seat_stay_bend1_plane=90.0, fork_blade_bend1_pos=150.0,
             fork_blade_bend1_offset=15.0)
CASES = {"chainstay plan bend": CS, "chainstay s bend": CS2, "seat stay": SS, "fork blade": BLADE,
         "all bent": ALL, "mixed": MIXED}


def make(**changes):
    values = dict(defaults(), **changes)
    return solve(values), values


def side_of(frame, values):
    return side_view(frame, bb_shell_od=values["bb_shell_od"])


def views_of(frame, values):
    return {v.name: v for v in _rear(frame, values)}


def tube(frame, name):
    return next(t for t in frame.tubes if t.name == name)


def segments(items):
    """Every straight piece of lines and polylines in `items`, as point pairs."""
    out = []
    for i in items:
        if isinstance(i, Line):
            out.append((i.a, i.b))
        elif isinstance(i, Polyline):
            out += list(zip(i.points, i.points[1:]))
    return out


def points_of(items):
    return [p for a, b in segments(items) for p in (a, b)]


def texts(view):
    found = []

    def walk(items):
        for i in items:
            if isinstance(i, Marked):
                walk(i.items)
            elif isinstance(i, Text):
                found.append(i)

    walk(view.items)
    return found


def dense(frame, t, axes, step=0.25):
    """The tube's centre line from its dropout node as (s, projected point), every `step` mm."""
    path = path_of(frame.nodes, t)
    n = math.ceil(path.length / step)
    return [(path.length * i / n, tuple(path.point_at(path.length * i / n)[a] for a in axes))
            for i in range(n + 1)]


# --- straight invariance --------------------------------------------------------------------


def test_straight_views_unchanged():
    """FR-18, FR-19: with no bends every view is exactly what it was before curves."""
    assert json.loads(json.dumps(straight_dump())) == json.loads(FIXTURE.read_text())


def test_straight_stay_keeps_its_view_beside_a_bent_one():
    """The views of a stay that does not bend are those of the straight design, whatever the
    other stay does: the nodes do not move (FR-5)."""
    straight = views_of(*make())
    bent = views_of(*make(**CS))
    assert bent["seat_stay_true"] == straight["seat_stay_true"]
    assert bent["chainstay_true"] != straight["chainstay_true"]


# --- outlines: parallel lines and concentric arcs, along the taper -------------------------


def test_blade_outline_is_concentric_arcs():
    """FR-18: a fork blade bent in the side plane is exactly a circle in the side view. Its
    edges are parallel to the legs and, round the bend, circles about the arc's centre of
    radius R + r and R - r (r the blade's radius)."""
    frame, values = make(**BLADE)
    blade = tube(frame, "fork_blade_l")
    a, b = (frame.nodes[blade.end], frame.nodes[blade.start])  # dropout, crown
    out, up = bend_axes(a, b, side=1, rake=_rake(frame))
    pos, off, rad = 60.0, 12.0, 150.0
    axis = [(q - p) / math.dist(a, b) for p, q in zip(a, b)]
    vertex = [p + pos * c + off * u for p, c, u in zip(a, axis, up)]
    d1 = [(v - p) / math.dist(a, vertex) for p, v in zip(a, vertex)]
    d2 = [(q - v) / math.dist(vertex, b) for v, q in zip(vertex, b)]
    turn = math.acos(sum(x * y for x, y in zip(d1, d2)))
    tangent = rad * math.tan(turn / 2)
    start = [v - tangent * d for v, d in zip(vertex, d1)]
    inward = [y - sum(p * q for p, q in zip(d1, d2)) * x for x, y in zip(d1, d2)]
    norm = math.sqrt(sum(x * x for x in inward))
    centre = [s + rad * i / norm for s, i in zip(start, inward)]
    cx, cz = centre[0], centre[2]
    r = blade.od / 2

    edges = [p for g in _group(side_of(frame, values), "OutlineForkBlade") if isinstance(g, Line)
             for p in (g.a, g.b)]

    def angle_from_start(p):
        x0, z0 = start[0] - cx, start[2] - cz
        ang = math.atan2(x0 * (p[1] - cz) - z0 * (p[0] - cx), x0 * (p[0] - cx) + z0 * (p[1] - cz))
        return ang if abs(ang) > 1e-12 else 0.0

    sense = math.copysign(1.0, d1[0] * d2[2] - d1[2] * d2[0])  # the way the blade turns
    in_arc = [p for p in edges
              if 1e-6 < sense * angle_from_start(p) < turn - 1e-6]
    assert len(in_arc) >= 2 * math.degrees(turn) - 2  # about one point a degree, per edge
    for p in in_arc:
        d = math.dist(p, (cx, cz))
        # the blades splay a little out of the side plane: the projected arc is a hair off round
        assert min(abs(d - (rad + r)), abs(d - (rad - r))) < 0.02, d
    assert {round(math.dist(p, (cx, cz)) - rad, 1) for p in in_arc} == {round(r, 1), round(-r, 1)}
    # Along the legs: parallel to them, r from the leg's line.
    for p in edges:
        flat = math.hypot(d1[0], d1[2])  # the leg as it is in the side view
        along = ((p[0] - a[0]) * d1[0] + (p[1] - a[2]) * d1[2]) / flat
        if 0 < along < math.dist(a, vertex) * flat - tangent - 1e-6:
            across = abs((p[0] - a[0]) * d1[2] - (p[1] - a[2]) * d1[0]) / flat
            assert across == pytest.approx(r, abs=1e-6)


def _rake(frame):
    bottom, top = frame.nodes["crown_race"], frame.nodes["head_tube_top"]
    length = math.dist(bottom, top)
    return ((top[2] - bottom[2]) / length, 0.0, -(top[0] - bottom[0]) / length)


@pytest.mark.parametrize("name,view", [("OutlineSeatStay", "side"), ("OutlineChainstay", "side"),
                                       ("OutlineSeatStayL", "plan"), ("OutlineChainstayL", "plan")])
def test_outline_follows_the_taper_along_the_curve(name, view):
    """FR-18, Review Focus 2: the half-width of a bent tube's outline, at any point along it,
    is the profile's at the developed distance there (sabcad.tapers.od_along), in either
    view. The distance is from the projected centre line, sampled densely from the model's
    own path; the seat stay and the chainstay both taper at the dropout by default."""
    frame, values = make(**CS, **SS)
    t = tube(frame, "seat_stay_l" if "SeatStay" in name else "chainstay_l")
    axes = (0, 2) if view == "side" else (0, 1)
    items = _group(side_of(frame, values) if view == "side" else views_of(frame, values)["plan"],
                   name)
    points = points_of(items)
    centre = dense(frame, t, axes)
    length = path_of(frame.nodes, t).length
    widths = set()
    for p in points:
        s, c = min(centre, key=lambda sc: math.dist(sc[1], p))
        r = od_along(t, s, length) / 2
        widths.add(round(r, 1))
        # the cap and trim lines end on the outline: a point is on an edge or within a cap
        assert math.dist(c, p) == pytest.approx(r, abs=0.03) or s in (0.0, length) or \
            math.dist(c, p) < r + 0.03, (p, s)
    assert len(widths) > 3  # the profile varies along the stay: not vacuous


def test_plan_bend_shows_fully_in_the_plan_and_foreshortened_in_the_side():
    """FR-18, FR-19: a bend in the plan plane (plane 0) has its offset in the plan; the side
    view shows only the offset's vertical share, the chord's slope times as much."""
    frame, values = make(**CS)
    t = tube(frame, "chainstay_l")
    a, b = frame.nodes[t.end], frame.nodes[t.start]

    def deviation(points, axes):
        p0, p1 = [tuple(n[i] for i in axes) for n in (a, b)]
        u = ((p1[0] - p0[0]), (p1[1] - p0[1]))
        n = math.hypot(*u)
        return max(abs((q[0] - p0[0]) * u[1] - (q[1] - p0[1]) * u[0]) / n for q in points)

    side_pts = points_of(_group(side_of(frame, values), "CentreChainstay"))
    plan_pts = points_of(_group(views_of(frame, values)["plan"], "CentreChainstayL"))
    arc_cut = 150.0 * (1 / math.cos(math.radians(5.9)) - 1)
    assert 20.0 - arc_cut - 0.5 < deviation(plan_pts, (0, 1)) <= 20.0 + 1e-6
    chord_slope = abs(a[2] - b[2]) / math.dist(a, b)
    assert deviation(side_pts, (0, 2)) < 20.0 * (chord_slope + 0.02)
    assert len(plan_pts) > 2 * 12  # the arc turns 11.7 degrees, sampled a degree at a time at most


def test_centre_line_is_the_projected_path():
    """FR-18: the centre line drawn is the model's centre line, projected: every drawn point
    is on the path's projection, and both nodes are its ends."""
    frame, values = make(**ALL)
    for tag, name in (("CentreSeatStay", "seat_stay_l"), ("CentreChainstay", "chainstay_l"),
                      ("CentreForkBlade", "fork_blade_l")):
        t = tube(frame, name)
        pts = points_of(_group(side_of(frame, values), tag))
        centre = [c for _, c in dense(frame, t, (0, 2), 0.1)]
        assert max(min(math.dist(p, c) for c in centre) for p in pts) < 0.06
        ends = [(frame.nodes[n][0], frame.nodes[n][2]) for n in (t.start, t.end)]
        for e in ends:
            assert min(math.dist(e, p) for p in pts) < 1e-6


# --- the bend table ---------------------------------------------------------------------------


def expected_rows(frame, name):
    """[(pos, arc start, arc end, offset, plane, radius, turn)] of a left tube, from the nodes
    and the bend inputs by the tangent-arc formulas; arc distances from the dropout node."""
    t = tube(frame, name)
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    rake = _rake(frame) if name.startswith("fork") else None
    out, up = bend_axes(a, b, side=1, rake=rake)
    chord = math.dist(a, b)
    axis = [(q - p) / chord for p, q in zip(a, b)]
    bends = sorted(t.bends, key=lambda k: k.pos)
    verts = [a]
    for k in bends:
        side = [math.cos(math.radians(k.plane)) * o + math.sin(math.radians(k.plane)) * u
                for o, u in zip(out, up)]
        verts.append([p + k.pos * c + k.offset * s for p, c, s in zip(a, axis, side)])
    verts.append(b)
    dirs = [[(q - p) / math.dist(v, w) for p, q in zip(v, w)] for v, w in zip(verts, verts[1:])]
    rows = []
    prev_end, prev_tan = 0.0, 0.0
    for i, k in enumerate(bends):
        turn = math.acos(sum(x * y for x, y in zip(dirs[i], dirs[i + 1])))
        tan = k.radius * math.tan(turn / 2)
        start = prev_end + math.dist(verts[i], verts[i + 1]) - prev_tan - tan
        end = start + k.radius * turn
        rows.append((k.pos, start, end, k.offset, k.plane, k.radius, math.degrees(turn)))
        prev_end, prev_tan = end, tan
    return rows


def _table(frame, values):
    return bend_table_view(frame)


def _row_texts(view):
    """{row tag: [cell texts in order]} of the bend table's rows (groups BendRow...)."""
    return {g.tag: [t.text for t in g.items if isinstance(t, Text)]
            for g in view.items if g.tag.startswith("BendRow")}


def test_bend_table_rows():
    """FR-19, FR-21: page 3's bend table has a row per bend point of each bent tube: tube,
    point, position, arc start and end (along the tube from the dropout node), offset,
    plane, radius, turn, and the tube's developed and chord lengths."""
    frame, values = make(**ALL)
    rows = _row_texts(_table(frame, values))
    assert sorted(rows) == ["BendRowChainstay1", "BendRowChainstay2", "BendRowForkBlade1",
                            "BendRowSeatStay1"]
    for tag, base, name in (("Chainstay", "chainstay", "chainstay_l"),
                            ("SeatStay", "seat stay", "seat_stay_l"),
                            ("ForkBlade", "fork blade", "fork_blade_l")):
        for k, row in enumerate(expected_rows(frame, name), 1):
            cells = rows[f"BendRow{tag}{k}"]
            pos, s0, s1, off, plane, rad, turn = row
            assert cells == [base.capitalize(), str(k), f"{pos:.1f}", f"{s0:.1f}", f"{s1:.1f}",
                             f"{off:.1f}", f"{plane:.1f}", f"{rad:.1f}", f"{turn:.1f}",
                             f"{frame.numbers['tube_length:' + name]:.1f}",
                             f"{frame.numbers['chord_length:' + name]:.1f}"], tag


def test_bend_table_heading_and_straight_design():
    """The table has a heading row naming the columns; a design with no bends has no table."""
    frame, values = make(**CS)
    heading = [t.text for g in _table(frame, values).items if g.tag == "BendTableHeading"
               for t in g.items if isinstance(t, Text)]
    assert heading == ["Tube", "Pt", "Pos", "Arc start", "Arc end", "Offset", "Plane", "Radius",
                       "Turn", "Developed", "Chord"]
    assert bend_table_view(make()[0]) is None


def test_chord_lengths_are_not_in_the_title_block():
    """FR-21: the chord lengths are in the bend table, not the title block, whose tube lengths
    are the developed lengths; a bent design's title numbers are those of a straight one."""
    frame, _ = make(**ALL)
    assert not any("hord" in label for label in title_numbers(frame.numbers))
    assert set(title_numbers(frame.numbers)) == set(title_numbers(make()[0].numbers))


# --- true-length views of a bent stay ----------------------------------------------------------


@pytest.mark.parametrize("base,tag,name", [("chainstay", "Chainstay", "chainstay_l"),
                                           ("seat_stay", "SeatStay", "seat_stay_l")])
def test_developed_strip(base, tag, name):
    """FR-19: a bent stay's true-length view has the developed strip: its centre line
    straightened, as long as the developed length, with a tick at the start and end of each
    arc (at the table's distances), and the developed length dimensioned."""
    frame, values = make(**ALL)
    view = views_of(frame, values)[f"{base}_true"]
    length = frame.numbers[f"tube_length:{name}"]
    [centre] = [i for i in _group(view, f"Centre{tag}Developed") if isinstance(i, Line)]
    assert centre.a == (0.0, 0.0)
    assert centre.b[0] == pytest.approx(length, abs=1e-6) and centre.b[1] == 0.0
    ticks = [i for i in _group(view, f"Dim{tag}Ticks") if isinstance(i, Line)]
    wanted = sorted(x for row in expected_rows(frame, name) for x in row[1:3])
    assert sorted(t.a[0] for t in ticks) == pytest.approx(wanted, abs=1e-6)
    assert all(t.a[0] == t.b[0] and t.a[1] < 0 < t.b[1] for t in ticks)  # across the strip
    labels = [t.text for t in texts(view)]
    assert f"{length:.1f}mm" in labels


def test_developed_strip_outline_follows_the_profile():
    """FR-18: the strip's edges follow the taper along the developed length: half-width
    od_along(s) / 2 at s from the dropout end."""
    frame, values = make(**SS)
    t = tube(frame, "seat_stay_l")
    length = frame.numbers["tube_length:seat_stay_l"]
    outline = _group(views_of(frame, values)["seat_stay_true"], "OutlineSeatStayDeveloped")
    pts = [p for p in points_of(outline) if p[1] > 0.1]  # the upper edge
    assert len(pts) >= 3
    for x, y in pts:
        if x < length - 20:  # the top end is cut to the cap
            assert y == pytest.approx(od_along(t, x, length) / 2, abs=1e-6), x


def test_bend_plane_view():
    """FR-19: the bend-plane view shows the curve in its bend plane, x along the chord from
    the dropout node and y across it: the centre line reaches the offset (less the arc's
    corner cut), and each bend has its position and offset dimensioned and its radius and
    turn stated."""
    frame, values = make(**CS)
    view = views_of(frame, values)["chainstay_true"]
    (pos, s0, s1, off, plane, rad, turn), = expected_rows(frame, "chainstay_l")
    pts = points_of(_group(view, "CentreChainstayBend"))
    y0 = points_of(_group(view, "CentreChainstayBendChord"))[0][1]  # the view sits below the strip
    pts = [(x, y - y0) for x, y in pts]
    cut = rad * (1 / math.cos(math.radians(turn / 2)) - 1)
    assert max(p[1] for p in pts) == pytest.approx(off - cut, abs=0.1)
    assert min(p[1] for p in pts) == pytest.approx(0.0, abs=1e-9)
    chord = frame.numbers["chord_length:chainstay_l"]
    assert (min(p[0] for p in pts), max(p[0] for p in pts)) == pytest.approx((0.0, chord), abs=1e-6)
    labels = [t.text for t in texts(view)]
    assert f"{pos:.1f}mm" in labels and f"{off:.1f}mm" in labels
    legend = [t for t in labels if t.startswith("Bend 1")]
    assert legend == [f"Bend 1: R{rad:.1f}mm, turn {turn:.1f}°"]


def test_two_planes_two_bend_plane_views():
    """Bends in different planes (0 and 90 degrees) do not share a plane: one bend-plane
    view for each plane, each dimensioning its own bends."""
    frame, values = make(**CS2)
    view = views_of(frame, values)["chainstay_true"]
    names = {g.tag for g in view.items}
    assert {"CentreChainstayBend1", "CentreChainstayBend2"} <= names
    labels = [t.text for t in texts(view)]
    assert sum(t.startswith("Bend ") for t in labels) == 2


# --- labels stay clear (FR-18, FR-21) ----------------------------------------------------------


def _shrunk(box, k=0.2):
    cx = sum(p[0] for p in box) / 4
    cy = sum(p[1] for p in box) / 4
    return [(x + math.copysign(min(k, abs(cx - x)), cx - x), y + math.copysign(
        min(k, abs(cy - y)), cy - y)) for x, y in box]


def _all_segments(items):
    segs = []
    for i in items:
        if isinstance(i, Marked):
            segs += _all_segments(i.items)
        elif isinstance(i, (Line, Polyline)):
            segs += segments([i])
        elif isinstance(i, Arc):
            from sabcad.drawing.primitives import arc_points
            pts = arc_points(i.centre, i.r, i.start_deg, i.end_deg)
            segs += list(zip(pts, pts[1:]))
        elif isinstance(i, Circle):
            from sabcad.drawing.primitives import arc_points
            pts = arc_points(i.centre, i.r, 0, 360)
            segs += list(zip(pts, pts[1:]))
    return segs


@pytest.mark.parametrize("name", list(CASES))
def test_labels_clear_on_every_view(name):
    """FR-18, FR-21: on page 2 and every view of page 3, no label overlaps another, or any
    line of the drawing (the label boxes, shrunk 0.2 mm)."""
    frame, values = make(**CASES[name])
    views = [side_of(frame, values), *_rear(frame, values), *filter(None, [bend_table_view(frame)])]
    for view in views:
        words = texts(view)
        boxes = [_shrunk(text_box(t)) for t in words]
        for i, a in enumerate(boxes):
            for j in range(i + 1, len(boxes)):
                assert not overlap(a, boxes[j]), (view.name, words[i].text, words[j].text)
        segs = _all_segments(view.items)
        for t, box in zip(words, boxes):
            for seg in segs:
                assert not overlap(box, list(seg)), (view.name, t.text, seg)


@pytest.mark.parametrize("name", list(CASES))
def test_pdf_has_three_pages_with_bends(name, tmp_path):
    """FR-17, FR-20: a bent design still makes the three-page sheet."""
    frame, values = make(**CASES[name])
    path = tmp_path / "sheet.pdf"
    path.write_bytes(make_pdf(frame, values, "2026-12-04"))
    assert len(pdf_tools.page_sizes_pt(path)) == 3


def test_dropout_view_cover_pieces_are_convex():
    """FR-19, tapers lesson: the pieces that hide the dropout's lines behind a bent stay's
    band are convex (the separating-axis clipping needs it), also where the stay bends close
    to the dropout."""
    from sabcad.drawing.rear import bent_covers
    frame, values = make(chainstay_bend1_pos=40.0, chainstay_bend1_offset=15.0,
                         chainstay_bend1_plane=90.0, chainstay_bend1_radius=60.0)
    for piece in bent_covers(frame, "chainstay_r", start="tang"):
        for i in range(len(piece)):
            (ax, ay), (bx, by), (cx, cy) = piece[i], piece[(i + 1) % len(piece)], piece[(i + 2) % len(piece)]
            assert (bx - ax) * (cy - by) - (by - ay) * (cx - bx) >= -1e-9, piece


def test_dropout_view_stub_follows_the_end_leg_then_the_bend():
    """FR-19: the dropout view's stay stub starts along the end leg, and bends where the
    stay does."""
    frame, values = make(chainstay_bend1_pos=40.0, chainstay_bend1_offset=15.0,
                         chainstay_bend1_plane=90.0, chainstay_bend1_radius=60.0)
    side = views_of(frame, values)["dropout_side"]
    pts = points_of(_group(side, "CentreChainstaySide"))
    t = tube(frame, "chainstay_r")
    path = path_of(frame.nodes, t)
    start = path.start_tangent
    first = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    n = math.hypot(*first)
    sx, sz = start[0], start[2]
    m = math.hypot(sx, sz)
    assert (first[0] / n, first[1] / n) == pytest.approx((sx / m, sz / m), abs=1e-6)
    assert len(pts) > 5  # not a single line
    assert sum(math.dist(p, q) for p, q in zip(pts, pts[1:])) == pytest.approx(80.0, abs=0.01)  # STAY_REACH


def test_bend_table_is_on_the_sheet_not_on_screen(tmp_path):
    """FR-28, FR-19: the bend table is in page 3 of the PDF and not in the views the web page
    shows (rear_views), as the title block is not."""
    frame, values = make(**MIXED)
    rear = _rear(frame, values)
    assert "bend_table" not in [v.name for v in rear]
    assert not any(isinstance(g, Marked) and g.tag.startswith("Bend")
                   for v in rear for g in v.items)
    path = tmp_path / "sheet.pdf"
    path.write_bytes(make_pdf(frame, values, "2026-12-04"))
    assert "Arc start" in pdf_tools.text(path, 3)
    assert "Arc start" not in pdf_tools.text(path, 2)
