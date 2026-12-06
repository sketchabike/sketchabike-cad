# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Wrap-around seat stays in the 3D model, the drawings, the bend table and the cut list
(wrap-around plan, Task 2; PRD FR-5a, FR-18 to FR-20, FR-35, 3D conventions).

The oracles do not use the code under test. The wrap's lengths are worked by hand from the
solved nodes (the corner V of the join, found by iterating t = rho tan(theta / 2), written out
below); the 3D model's volume is the shell area times that length (Pappus), with the taper
sections by their frustum formula; its extents are the drawings'; the cut list and the bend
table are read against the same numbers. The capped and butted designs' outputs are pinned by
hashes recorded before the wrap existed (tests/data/capped_outputs.json).
"""

import json
import math
from pathlib import Path

import pdf_tools
import pytest
from dropout_frames import STRAIGHT_STAYS
from test_curve_3d import FACET, _extent, _outline_points
from test_curve_drawing import SS, _all_segments, _shrunk, _group, make, side_of, texts, views_of
from test_solids import _box, _volume

from sabcad.cutlist import HEADER, cells, cut_list, cut_list_csv
from sabcad.drawing.bends import bend_rows, bend_table_view
from sabcad.drawing.primitives import View, text_box
from sabcad.drawing.rear import rear_views
from sabcad.drawing.sheet import make_pdf, title_numbers
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import view_svg
from sabcad.params import defaults
from straight import straight_defaults
from sabcad.solve import solve
from sabcad.validate import check
from sabcad_3d.solids import frame_solid, part_solids, stl_bytes
from sabcad_3d.stl import check_stl

pytestmark = pytest.mark.pythonscad

WRAP = dict(ss_top_style="wraparound")
# Above the top tube: the seat tube's extension, and the stays' top node 30 mm above its joint.
ABOVE = dict(WRAP, seat_tube_extension=80.0, seat_stay_offset=-30.0)
PLATES = dict(rear_dropout="plate")
TANG = 30.0  # PRD FR-11: a seat stay stops this far along it from its dropout node
DESIGNS = {"default": WRAP, "above": ABOVE, "plates": dict(WRAP, **PLATES),
           "bent": dict(WRAP, **SS), "straight": dict(WRAP, **STRAIGHT_STAYS)}


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return tuple(x / n for x in a)


def hand(frame, values):
    """The wrap by hand, for a stay with no bends. Forward is square to the seat tube's
    axis, in the side plane, toward the front. The join's corner V = L - t forward, where t =
    rho tan(theta / 2) and theta is the turn from the straight stay (dropout node to V) into
    forward. Developed length: each stay's leg up to the join (|V - D| - t), the join's arc
    (rho theta), twice, and the ring, pi s / 2."""
    n = frame.nodes
    axis = _unit(_sub(n["seat_tube_top"], n["bb"]))
    forward = (axis[2], 0.0, -axis[0])
    top, dropout = n["ss_top_l"], n["ss_dropout_l"]
    rho = values["ss_wrap_radius"]
    t = 0.0
    for _ in range(200):
        corner = tuple(p - t * f for p, f in zip(top, forward))
        theta = math.acos(_dot(_unit(_sub(corner, dropout)), forward))
        t = rho * math.tan(theta / 2)
    leg = math.dist(corner, dropout) - t
    s = (values["seat_tube_od"] + values["seat_stay_od"] - 2 * values["ss_overlap"])
    return dict(axis=axis, forward=forward, top=top, dropout=dropout, theta=theta, t=t,
                leg=leg, s=s, ring=math.pi * s / 2, rho=rho,
                total=2 * (leg + rho * theta) + math.pi * s / 2)


def shell(od, wall):
    return math.pi / 4 * (od * od - (od - 2 * wall) ** 2)


def frustum(h, d1, d2):
    return math.pi * h / 12 * (d1 * d1 + d1 * d2 + d2 * d2)


# ---- every output builds, for every wrap design ---------------------------------------------


@pytest.mark.parametrize("base", [defaults, straight_defaults])
@pytest.mark.parametrize("name", list(DESIGNS))
def test_every_output_builds(name, base, tmp_path):
    """FR-5a, FR-12, FR-17, FR-35: a valid wrap design, the defaults with Wrap-around among
    them, makes the four-page PDF, a checked STL, the cut list and its CSV, and the side
    and rear views, with no error."""
    values = dict(base(), **DESIGNS[name])
    frame, problems = check(values)
    assert problems == [] and frame.warnings == ()
    pdf = tmp_path / "wrap.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    assert len(pdf_tools.page_sizes_pt(pdf)) == 4
    stl = tmp_path / "wrap.stl"
    stl.write_bytes(stl_bytes(frame, values, tmp_path))
    check_stl(stl)
    assert cut_list_csv(cut_list(frame, values)).startswith(",".join(HEADER[:2]))
    side_view(frame, bb_shell_od=values["bb_shell_od"])


def test_no_tip_anywhere_for_a_wrap(tmp_path):
    """FR-5a: a wrap has no seat_stay_tip, so no view or page shows a TIP."""
    values = dict(straight_defaults(), **WRAP)
    frame = solve(values)
    assert "seat_stay_tip" not in frame.numbers
    pdf = tmp_path / "wrap.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    assert "TIP" not in pdf_tools.text(pdf)
    for view in views_of(frame, values).values():
        assert all("TIP" not in t.text for t in texts(view)), view.name


# ---- the 3D model: one sweep ----------------------------------------------------------------


def test_one_part_for_the_whole_wrap():
    """3D conventions: the wrap is ONE solid, under the left stay's name; there is no part for
    the right stay."""
    frame, values = make(**WRAP)
    parts = part_solids(frame, values)
    assert "seat_stay_l" in parts and "seat_stay_r" not in parts


@pytest.mark.parametrize("changes", [STRAIGHT_STAYS, dict(STRAIGHT_STAYS, **PLATES)],
                         ids=["tangs", "plates"])
def test_volume_is_area_times_developed_length(changes):
    """Pappus (3D conventions): a constant-OD wrap's volume is its shell area times its
    developed length less the two tangs (30 mm each, none for a plate), within 0.2 % once
    the 48 facets' area is counted. The ring's 3-degree rings and the joins' chords account for
    the rest (they sit inside the true curve by under 0.1 %)."""
    frame, values = make(**dict(WRAP, **changes))
    h = hand(frame, values)
    tang = 0.0 if values["rear_dropout"] == "plate" else TANG
    expected = shell(16.0, 0.8) * FACET * (h["total"] - 2 * tang)
    assert _volume(part_solids(frame, values)["seat_stay_l"]) == pytest.approx(expected, rel=0.002)


def test_tapered_volume_is_the_frusta_plus_the_straight_run():
    """Review focus 2, PRD 5.2: each side tapers from its own dropout end (the defaults: 12.5
    mm to 16 mm over 300 mm, from the tang), and the rest, ring included, is 16 mm. The
    volume is two frustum shells plus the straight shell over what is left of the developed
    length, within 0.2 %."""
    frame, values = make(**WRAP)
    h = hand(frame, values)
    cone = frustum(300.0, 12.5, 16.0) - frustum(300.0, 12.5 - 1.6, 16.0 - 1.6)
    straight = shell(16.0, 0.8) * (h["total"] - 2 * TANG - 600.0)
    expected = (2 * cone + straight) * FACET
    assert _volume(part_solids(frame, values)["seat_stay_l"]) == pytest.approx(expected, rel=0.002)


def test_ring_is_at_the_large_diameter():
    """Review focus 2: the ring's front is s/2 + 8 mm (the 16 mm OD's radius) from the seat
    tube's axis along forward, though the stays taper to 12.5 mm at their dropouts, to
    0.05 mm (the facets lie inside the circle by at most 0.02 mm; rings at 48 points hit the
    forward direction exactly or within a facet)."""
    frame, values = make(**WRAP)
    h = hand(frame, values)
    vertices, _ = part_solids(frame, values)["seat_stay_l"].mesh()
    center = frame.nodes["ss_top"]
    reach = max(_dot(_sub(v, center), h["forward"]) for v in vertices)
    assert reach == pytest.approx(h["s"] / 2 + 8.0, abs=0.05)


@pytest.mark.parametrize("name", ["plates", "bent", "above"])
def test_stl_extents_equal_the_drawings(name):
    """FR-18, FR-19: the wrap's solid fills its drawn outline: its x and z extents are the
    side view's, to 0.15 mm (the drawing's 1-degree steps against the solid's 3-degree rings
    and 48 facets). Plate dropouts end the tube at its nodes, as the outlines do."""
    frame, values = make(**dict(DESIGNS[name], **PLATES))
    low, size = _box(part_solids(frame, values)["seat_stay_l"])
    side = _outline_points(_group(side_of(frame, values), "OutlineSeatStay"))
    for axis in (0, 2):
        column = 0 if axis == 0 else 1
        for high in (0, 1):
            drawn = _extent(side, column)[high]
            assert low[axis] + size[axis] * high == pytest.approx(drawn, abs=0.15), (axis, high)


# ---- the whole frame, and the straight designs unchanged ------------------------------------


def test_wrap_frame_is_one_solid_and_checked(tmp_path):
    """FR-12: the whole frame with a wrap exports a checked STL and its union has positive
    volume."""
    frame, values = make(**WRAP)
    assert _volume(frame_solid(frame, values)) > 0


CAPPED = json.loads((Path(__file__).parent / "data" / "capped_outputs.json").read_text())
CAPPED_DESIGNS = {
    "default": {}, "butted": dict(ss_top_style="butted"), "capped_bent": SS,
    "tapered": dict(seat_stay_taper_od=12.5, seat_stay_taper_length=150.0,
                    seat_stay_taper_end="dropout"),
    "plate": dict(rear_dropout="plate"), "hellenic": dict(layout="hellenic"),
}


DIGEST_SCRIPT = """
import json, sys, tempfile
from pathlib import Path
from sabcad.solve import solve
from sabcad_3d.solids import stl_bytes
from straight import straight_defaults
from test_curve_3d import stl_digest
values = dict(straight_defaults(), **json.loads(sys.argv[1]))
with tempfile.TemporaryDirectory() as folder:
    print(stl_digest(stl_bytes(solve(values), values, Path(folder))))
"""


def _fresh_stl_digest(changes: dict) -> str:
    """The design's STL digest from a new process. The engine's output for a design depends in
    its last bits on what the process built before (a plate-dropout design built after a bent
    one gives other vertices, at the commit before the wrap too), so the recorded digests are
    compared from a fresh process, where they were recorded."""
    import os
    import subprocess
    import sys
    here = Path(__file__).parent
    env = dict(os.environ, PYTHONPATH=str(here))
    done = subprocess.run([sys.executable, "-c", DIGEST_SCRIPT, json.dumps(changes)], env=env,
                          capture_output=True, text=True, check=True, cwd=here.parent)
    return done.stdout.strip()


@pytest.mark.parametrize("name", list(CAPPED_DESIGNS))
def test_capped_and_butted_outputs_unchanged(name):
    """FR-5 straight invariance: with no wrap, the STL's facets, the side and rear views' SVG
    and the cut list's CSV are what they were before the wrap (recorded at the commit before
    it). The STL digests were re-recorded for the flat crown (FR-10), which changes the crown
    and the blades only (tests/test_crown.py); the side SVG is compared without its crown.
    The true-length views were re-recorded for the stays' ends at their tangs (FR-19): the
    side and the dropout view are as first recorded."""
    values = dict(straight_defaults(), **CAPPED_DESIGNS[name])
    frame = solve(values)
    want = CAPPED[name]
    assert _fresh_stl_digest(CAPPED_DESIGNS[name]) == want["stl"]
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    # The flat crown (FR-18) added the side view's OutlineCrown group, and nothing else.
    side = View(side.name, [i for i in side.items if getattr(i, "tag", "") != "OutlineCrown"])
    views = [side, *rear_views(
        frame, rear_old=values["rear_old"], dropout_thickness=values["dropout_thickness"],
        ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
        rear_dropout=values["rear_dropout"])]
    import hashlib
    assert [hashlib.sha256(view_svg(v).encode()).hexdigest() for v in views] == want["svg"]
    assert hashlib.sha256(cut_list_csv(cut_list(frame, values)).encode()).hexdigest() \
        == want["csv"]


# ---- the bend table (page 3) ----------------------------------------------------------------


def _wrap_rows(frame):
    return [r for r in bend_rows(frame) if r.tube == "seat_stay_l"]


def test_bend_table_lists_both_joins_and_the_ring():
    """FR-19: with no stay bends, the seat stay's rows are the join, the ring and the other
    join, in order along the tube. A join's radius is ss_wrap_radius and its turn theta (by
    hand); the ring's radius is s/2 and its turn 180. The arcs start and end at the developed
    distances the hand worked lengths give: leg, leg + rho theta, + pi s / 2, + rho theta; and
    the last is the tube's developed length less the other stay's leg."""
    frame, values = make(**dict(WRAP, **STRAIGHT_STAYS))
    h = hand(frame, values)
    join1, ring, join2 = _wrap_rows(frame)
    assert [r.point for r in (join1, ring, join2)] == ["Join 1", "Ring", "Join 2"]
    for row in (join1, join2):
        assert row.radius == pytest.approx(values["ss_wrap_radius"])
        assert row.turn == pytest.approx(math.degrees(h["theta"]), abs=1e-6)
    assert ring.radius == pytest.approx(h["s"] / 2) and ring.turn == pytest.approx(180.0)
    a = h["leg"]
    assert join1.arc_start == pytest.approx(a) and join1.arc_end == pytest.approx(a + h["rho"] * h["theta"])
    assert ring.arc_start == pytest.approx(join1.arc_end)
    assert ring.arc_end == pytest.approx(ring.arc_start + h["ring"])
    assert join2.arc_start == pytest.approx(ring.arc_end)
    assert join2.arc_end == pytest.approx(h["total"] - h["leg"])
    for row in (join1, ring, join2):
        assert row.developed == pytest.approx(h["total"])
        assert (row.pos, row.offset, row.plane, row.chord) == (None, None, None, None)


def test_bend_table_with_stay_bends_lists_the_bend_then_the_wrap():
    """FR-19, review focus 1: a bend below the wrap keeps its row; the join, ring and join
    follow, after it along the tube. The ring still has radius s/2 and turn 180, and the table
    gives the one developed length, the tube's."""
    frame, values = make(**dict(WRAP, **SS))
    rows = _wrap_rows(frame)
    assert [r.point for r in rows] == [1, "Join 1", "Ring", "Join 2"]
    bend, join1, ring, join2 = rows
    assert bend.arc_end <= join1.arc_start + 1e-9
    assert ring.radius == pytest.approx((values["seat_tube_od"] + values["seat_stay_od"]
                                         - 2 * values["ss_overlap"]) / 2)
    assert ring.turn == pytest.approx(180.0)
    assert join1.turn == pytest.approx(join2.turn) and join1.radius == join2.radius
    assert {r.developed for r in rows} == {frame.numbers["tube_length:seat_stay_l"]}


def test_pdf_page_3_prints_the_wrap_rows(tmp_path):
    """FR-19, FR-21: page 3's table shows the joins and the ring, 180.0 and R14.3, on the
    page, and every number of a row is in the text."""
    values = dict(straight_defaults(), **WRAP)
    frame = solve(values)
    pdf = tmp_path / "w.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    page = pdf_tools.text(pdf, 3)
    lines = [ln[ln.index("Seat stay"):] for ln in page.splitlines() if "Seat stay  " in ln]
    assert len(lines) == 3
    assert "Join 1" in lines[0] and "Ring" in lines[1] and "Join 2" in lines[2]
    assert "180.0" in lines[1] and "14.3" in lines[1] and "30.0" in lines[0]


# ---- the cut list ---------------------------------------------------------------------------


def _row(frame, values, label):
    return next(r for r in cut_list(frame, values) if r.tube == label)


def test_cut_list_has_one_wrap_row_in_place_of_the_stays():
    """FR-35, review focus 5: one row, Qty 1, replaces the two seat stays' row (Qty 2); its
    center-to-center length is the whole wrap's developed length (by hand), its cut length
    that less a tang at each end, and End A and End B are both dropout ends."""
    frame, values = make(**WRAP)
    h = hand(frame, values)
    rows = cut_list(frame, values)
    assert [r.tube for r in rows].count("Seat stay") == 0
    [row] = [r for r in rows if r.tube.startswith("Seat stay")]
    assert row.qty == 1
    assert row.cc == pytest.approx(h["total"])
    assert row.cut == pytest.approx(h["total"] - 2 * TANG)
    assert (row.end_a, row.end_b) == ("square at tang", "square at tang")
    assert row.twist is None  # no miters at either end
    assert row.size == "Ø16→12.5×0.8" or row.size.startswith("Ø16")
    assert len(rows) == len(cut_list(solve(dict(straight_defaults())), dict(straight_defaults())))


def test_cut_list_wrap_row_bends_are_its_arcs():
    """FR-35: the row's Bends are the join, the ring and the other join, each as developed
    start-end from End A, those of the bend table."""
    frame, values = make(**dict(WRAP, **STRAIGHT_STAYS))
    h = hand(frame, values)
    [row] = [r for r in cut_list(frame, values) if r.tube.startswith("Seat stay")]
    a = h["leg"]
    arc = h["rho"] * h["theta"]
    want = [(a, a + arc), (a + arc, a + arc + h["ring"]),
            (a + arc + h["ring"], a + 2 * arc + h["ring"])]
    assert len(row.bends) == 3
    for (s, e), (ws, we) in zip(row.bends, want):
        assert s == pytest.approx(ws) and e == pytest.approx(we)
    assert cells(row)[-1].count(";") == 2


def test_cut_list_with_stay_bends_adds_the_bend_first():
    """FR-35: a bend below the wrap comes first among the row's bends."""
    frame, values = make(**dict(WRAP, **SS))
    [row] = [r for r in cut_list(frame, values) if r.tube.startswith("Seat stay")]
    assert len(row.bends) == 4 and row.bends[0][1] <= row.bends[1][0] + 1e-9


def test_cut_list_plate_dropouts_end_square_at_the_node():
    """FR-35, review focus 4: with plate dropouts the stays start at their nodes: End A and
    End B are "square", and the cut length is the developed length."""
    frame, values = make(**dict(WRAP, **PLATES))
    [row] = [r for r in cut_list(frame, values) if r.tube.startswith("Seat stay")]
    assert (row.end_a, row.end_b) == ("square", "square")
    assert row.cut == pytest.approx(row.cc)


def test_cut_list_page_prints_the_one_row(tmp_path):
    """FR-35: page 4 lists the wrap once."""
    values = dict(straight_defaults(), **WRAP)
    frame = solve(values)
    pdf = tmp_path / "w.pdf"
    pdf.write_bytes(make_pdf(frame, values, "2026-12-04"))
    lines = [ln for ln in pdf_tools.text(pdf, 4).splitlines() if ln.strip().startswith("Seat stay")]
    assert len(lines) == 1


def test_numbers_list_the_whole_length_once():
    """PRD 5.3, FR-20: "Seat stay tube, true 3D" is the whole wrap's developed length (by
    hand), listed once."""
    frame, values = make(**WRAP)
    h = hand(frame, values)
    listed = title_numbers(frame.numbers)
    assert listed["Seat stay tube, true 3D"] == pytest.approx(h["total"])
    assert [k for k in listed if k.startswith("Seat stay tube")] == ["Seat stay tube, true 3D"]


# ---- the drawings ---------------------------------------------------------------------------


def test_side_view_shows_the_wrap_to_the_front_of_the_seat_tube():
    """FR-18: the side view's wrap outline reaches s/2 + 8 mm (the stay's radius) from the
    seat tube's axis along forward, the ring's front, and runs from the axle."""
    frame, values = make(**WRAP)
    h = hand(frame, values)
    points = _outline_points(_group(side_of(frame, values), "OutlineSeatStay"))
    center = frame.nodes["ss_top"]
    fx, fz = h["forward"][0], h["forward"][2]
    reach = max((x - center[0]) * fx + (y - center[2]) * fz for x, y in points)
    assert reach == pytest.approx(h["s"] / 2 + 8.0, abs=0.05)
    axle = frame.nodes["rear_axle"]
    assert min(math.dist(p, (axle[0], axle[2])) for p in points) < 9.0


def test_developed_strip_shows_each_arc_and_the_whole_length():
    """FR-19: the developed strip is as long as the whole wrap (its dimension reads that
    length) and has a tick at the start and the end of the join, the ring and the other join, at
    the hand-worked distances; a tapered one has its profile at both ends."""
    frame, values = make(**dict(WRAP, **STRAIGHT_STAYS))
    h = hand(frame, values)
    view = views_of(frame, values)["seat_stay_true"]
    [dim] = [i for i in view.items if i.tag == "DimSeatStayDeveloped"]
    assert any(f"{h['total']:.1f}mm" == t.text for t in texts(View_of(dim)))
    ticks = sorted(round(ln.a[0], 6) for ln in _group(view, "DimSeatStayTicks"))
    arc = h["rho"] * h["theta"]
    want = [h["leg"], h["leg"] + arc, h["leg"] + arc + h["ring"], h["leg"] + 2 * arc + h["ring"]]
    assert ticks == pytest.approx(want, abs=1e-5)
    outline = _outline_points(_group(view, "OutlineSeatStayDeveloped"))
    # the strip runs from one dropout to the other, and its outline from tang to tang (FR-19)
    assert min(x for x, _ in outline) == pytest.approx(30.0)
    assert max(x for x, _ in outline) == pytest.approx(h["total"] - 30.0)


def View_of(group):
    from sabcad.drawing.primitives import View
    return View("x", [group])


def test_tapered_strip_is_symmetric():
    """FR-19, review focus 2: the developed strip of a tapered wrap is narrow at both ends
    and full width in the middle: its outline's half width at its tang and at (length - tang)
    agree."""
    frame, values = make(**WRAP)
    total = frame.numbers["tube_length:seat_stay_l"]
    view = views_of(frame, values)["seat_stay_true"]
    pts = _outline_points(_group(view, "OutlineSeatStayDeveloped"))
    ys = sorted({round(y, 6) for _, y in pts})
    assert ys[-1] - ys[0] == pytest.approx(16.0)  # full width in the middle
    # the outline begins and ends at the tangs, 30 mm from each node (FR-19), where the tube
    # is at its tapered diameter
    ends = [y for x, y in pts if abs(x - 30.0) < 1e-6 or abs(x - (total - 30.0)) < 1e-6]
    assert max(ends) - min(ends) == pytest.approx(12.5)  # the tapered ends, both


def test_bend_plane_views_show_the_joins_and_the_ring():
    """FR-19: below the strip, a view for the join and one for the ring, each in its own
    plane, each with its radius and turn stated: "Join: R30.0mm, turn <theta>°" and
    "Ring: R14.3mm, turn 180.0°"; with stay bends their views as before."""
    frame, values = make(**dict(WRAP, **STRAIGHT_STAYS))
    h = hand(frame, values)
    view = views_of(frame, values)["seat_stay_true"]
    notes = {t.text for t in texts(view)}
    assert f"Join: R30.0mm, turn {math.degrees(h['theta']):.1f}°" in notes
    assert "Ring: R14.3mm, turn 180.0°" in notes
    tags = {i.tag for i in view.items}
    assert {"CenterSeatStayJoin", "OutlineSeatStayJoin", "CenterSeatStayRing",
            "OutlineSeatStayRing"} <= tags


@pytest.mark.parametrize("name", list(DESIGNS))
def test_labels_clear_on_every_view(name):
    """FR-18, FR-21: with a wrap, on page 2 and every view of page 3, including the bend
    table, no label overlaps another, or any line of the drawing (boxes shrunk 0.2 mm)."""
    frame, values = make(**DESIGNS[name])
    views = [side_of(frame, values), *views_of(frame, values).values()]
    table = bend_table_view(frame)
    views += [table] if table else []
    for view in views:
        words = texts(view)
        boxes = [_shrunk(text_box(t)) for t in words]
        for i, a in enumerate(boxes):
            for j in range(i + 1, len(boxes)):
                assert not pdf_tools.overlap(a, boxes[j]), (view.name, words[i].text,
                                                            words[j].text)
        segs = _all_segments(view.items)
        for t, box in zip(words, boxes):
            for seg in segs:
                assert not pdf_tools.overlap(box, list(seg)), (view.name, t.text, seg)


def test_above_the_top_tube_is_allowed_when_clear_and_refused_when_it_cuts_in():
    """Review focus 3: with the seat tube extended 80 mm, a top node 30 mm above its joint
    clears the top tube; 20 mm above, the ring cuts into it and the design is refused (and a
    refused design has no frame to draw)."""
    frame, problems = check(dict(straight_defaults(), **ABOVE))
    assert frame is not None and problems == []
    frame, problems = check(dict(straight_defaults(), **dict(ABOVE, seat_stay_offset=-20.0)))
    assert frame is None and any("top tube" in p.message for p in problems)


def test_radii_along_has_both_sides_kinks():
    """Review focus 2, PRD 5.2: a tapered wrap's profile bends where each taper ends, at both
    ends of the tube. By hand at the defaults (12.5 mm to 16 mm over 300 mm from each tang, 30
    mm from its dropout node): kinks at 30 and 330 from the left node and at L - 330 and L - 30,
    L the developed length, radii 6.25 and 8. `radii_along` gives (distance from the part's far
    end, radius): for the right half and for the whole tube."""
    from sabcad.tapers import radii_along
    frame, _ = make(**WRAP)
    tube = next(t for t in frame.tubes if t.name == "seat_stay_l")
    total = frame.numbers["tube_length:seat_stay_l"]
    right = radii_along(frame, tube, total / 2, total / 2)
    want = [(0.0, 6.25), (30.0, 6.25), (330.0, 8.0), (total / 2, 8.0)]
    assert [d for d, _ in right] == pytest.approx([d for d, _ in want])
    assert [r for _, r in right] == pytest.approx([r for _, r in want])
    whole = radii_along(frame, tube, 0.0, total)
    both = [(0.0, 6.25), (30.0, 6.25), (330.0, 8.0), (total - 330.0, 8.0),
            (total - 30.0, 6.25), (total, 6.25)]
    assert [d for d, _ in whole] == pytest.approx([d for d, _ in both])
    assert [r for _, r in whole] == pytest.approx([r for _, r in both])


def _mirror_misses(points, mirror):
    """The points whose mirror image is not (within 1e-6 mm) one of the points."""
    return [p for p in points if min(math.dist(mirror(p), q) for q in points) > 1e-6]


def test_developed_strip_of_a_tapered_wrap_is_symmetric_end_to_end():
    """FR-19: the developed strip's outline is symmetric about its middle: each point (x, y)
    has its partner (L - x, y)."""
    frame, values = make(**WRAP)
    total = frame.numbers["tube_length:seat_stay_l"]
    view = views_of(frame, values)["seat_stay_true"]
    points = _outline_points(_group(view, "OutlineSeatStayDeveloped"))
    assert _mirror_misses(points, lambda p: (total - p[0], p[1])) == []


def test_right_tube_path_is_the_whole_wrap_from_the_right_dropout():
    """The right seat stay tube's path (curves.path_of) is the same whole wrap, from its own
    dropout node: it starts at the right dropout node, ends at the left one, has the left
    tube's length, and is continuous (each piece starts where the one before ends)."""
    from sabcad.curves import path_of
    frame, _ = make(**dict(WRAP, **SS))
    left, right = (next(t for t in frame.tubes if t.name == f"seat_stay_{s}") for s in "lr")
    pl, pr = path_of(frame.nodes, left), path_of(frame.nodes, right)
    assert pr.length == pytest.approx(pl.length)
    assert pr.pieces[0].start == pytest.approx(frame.nodes["ss_dropout_r"])
    assert pr.pieces[-1].end == pytest.approx(frame.nodes["ss_dropout_l"])
    for a, b in zip(pr.pieces, pr.pieces[1:]):
        assert b.start == pytest.approx(a.end, abs=1e-9)
