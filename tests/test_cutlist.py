# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The cut list rows from the solved frame (cut-list plan, Task 1).

The oracles do not use the code under test. A miter's long and short points are brute
forced from the plan's closed form, d(phi) = (sqrt(R^2 - (r sin phi)^2) + r cos phi cos theta) /
sin theta, over 200 000 angles. The long point is where the tube reaches farthest toward its
receiver (the least d: the wings of a fishmouth), the short point where it stops farthest from
it (the greatest d, the crown); sabcad.stay_tops.length_to_tip, written before the cut list,
measures the same farthest material and is the cross-check. The default design's lengths are
worked by hand from its nodes and that formula. A bent tube's bends are page 3's bend table.
"""

import csv
import io
import math
import subprocess
import sys
from pathlib import Path

import pytest
from dropout_frames import frame as solved
from dropout_frames import values as values_of

from sabcad import joints
from sabcad.curves import leg_direction, path_of
from sabcad.cutlist import HEADER, CutRow, cut_list, cut_list_csv, miter, twist
from sabcad.drawing.bends import bend_rows
from sabcad.stay_tops import length_to_tip

REPO = Path(__file__).resolve().parents[1]
TANG = {"chainstay": 35.0, "seat_stay": 30.0, "fork_blade": 30.0}  # PRD FR-11 defaults
BRUTE = 200_000
Y_AXIS = (0.0, 1.0, 0.0)  # the BB shell's axis


def d(phi, r, R, theta):
    """The plan's oracle: the distance along the tube from the node to where the line at
    angle phi round the tube leaves the receiver."""
    return (math.sqrt(max(0.0, R * R - (r * math.sin(phi)) ** 2))
            + r * math.cos(phi) * math.cos(theta)) / math.sin(theta)


def long_short(r, R, theta):
    """(long, short) by brute force: the least and the greatest d. r < R."""
    ds = [d(2 * math.pi * k / BRUTE, r, R, theta) for k in range(BRUTE)]
    return min(ds), max(ds)


def unit(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def theta_between(u, w):
    return math.acos(sum(a * b for a, b in zip(u, w)))


def rows_of(**changes):
    frame = solved(**changes)
    return frame, values_of(**changes), {r.tube: r for r in cut_list(frame, values_of(**changes))}


def hand_long(frame, tube_name, node, receiver_axis, r, R):
    """The long point of the end of `tube_name` at `node`, by hand: the tube's axis from
    the node into the tube, the receiver's axis, and the brute-force closed form."""
    n = frame.nodes
    t = next(t for t in frame.tubes if t.name == tube_name)
    far = n[t.end] if node == t.start else n[t.start]
    u = unit(sub(far, n[node]))
    return long_short(r, R, theta_between(u, receiver_axis))[0]


# ---- the miter's long and short points ----------------------------------------------------


def test_perpendicular_miter():
    """A tube square to its receiver: the long point is sqrt(R^2 - r^2) from the node,
    along the wings 90 degrees round, and the short point R, on the crown."""
    r, R = 11.1, 19.0
    m = miter((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), r, R)
    assert m.long == pytest.approx(math.sqrt(R * R - r * r), abs=1e-6)
    assert m.short == pytest.approx(R, abs=1e-6)
    assert m.angle == pytest.approx(90.0)
    assert not m.definite  # two long points, on opposite sides: no one direction


@pytest.mark.parametrize("deg", [35.0, 60.0, 75.0, 90.0, 110.0, 150.0])
@pytest.mark.parametrize("r, R", [(8.0, 14.3), (11.1, 19.0), (14.3, 14.3), (16.0, 18.0)])
def test_oblique_miter_against_the_closed_form(deg, r, R):
    theta = math.radians(deg)
    u = (1.0, 0.0, 0.0)
    w = (math.cos(theta), 0.0, math.sin(theta))
    m = miter(u, w, r, R)
    lo, hi = long_short(r, R, theta)
    assert m.long == pytest.approx(lo, abs=1e-5)
    assert m.short == pytest.approx(hi, abs=1e-5)
    assert m.angle == pytest.approx(min(deg, 180 - deg), abs=1e-9)  # between the lines


@pytest.mark.parametrize("deg", [40.0, 65.0, 90.0, 120.0])
def test_long_point_is_the_farthest_material(deg):
    """The stay_tops tip, found a different way, is the length less the miter's long
    point: a butted stay of length L on a receiver axis through its node."""
    r, R, length = 8.0, 14.3, 300.0
    u = unit((-0.7, 0.2, 0.6))
    # A receiver axis at `deg` to the stay, in the plane of the stay and a side direction.
    side = unit((u[1], -u[0], 0.0))
    theta = math.radians(deg)
    w = tuple(math.cos(theta) * a + math.sin(theta) * b for a, b in zip(u, side))
    top = (10.0, 20.0, 30.0)
    dropout = tuple(t + length * a for t, a in zip(top, u))
    axis = (tuple(t - 100 * a for t, a in zip(top, w)),
            tuple(t + 100 * a for t, a in zip(top, w)))
    tip = length_to_tip(dropout_end=dropout, top_node=top, stay_od=2 * r, style="butted",
                        cap_angle_deg=0.0, receiving_axis=axis, receiving_od=2 * R)
    assert length - miter(u, w, r, R).long == pytest.approx(tip, abs=1e-3)


@pytest.mark.parametrize("deg", [60.0, 90.0, 120.0])
def test_tube_wider_than_its_receiver(deg):
    """Only the lines that meet the receiver (|r sin phi| < R) have a point on it: the long
    and short points are the least and greatest d over those, finite and from the oracle."""
    r, R, theta = 22.0, 19.0, math.radians(deg)
    meeting = [2 * math.pi * k / BRUTE for k in range(BRUTE)
               if abs(r * math.sin(2 * math.pi * k / BRUTE)) < R]
    edge = math.asin(R / r)  # the lines that just touch it: the sqrt's end, where d is least
    ds = [d(phi, r, R, theta) for phi in meeting + [edge, math.pi - edge, math.pi + edge,
                                                    2 * math.pi - edge]]
    m = miter((1.0, 0.0, 0.0), (math.cos(theta), 0.0, math.sin(theta)), r, R)
    assert m.long == pytest.approx(min(ds), abs=1e-4)
    assert m.short == pytest.approx(max(ds), abs=1e-4)
    assert m.wider


def test_a_narrower_tube_is_not_wider():
    assert not miter((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), 11.1, 19.0).wider


def test_wider_tube_end_text_carries_the_note():
    """A 40 mm top tube on the 28.6 mm seat tube and the 36 mm head tube: marked."""
    frame, _, rows = rows_of(top_tube_od=40.0)
    assert rows["Top tube"].end_a.endswith("° to Ø28.6 (tube wider than receiver)")
    assert rows["Top tube"].end_b.endswith("° to Ø36.0 (tube wider than receiver)")
    n = frame.nodes
    seat_axis = unit(sub(n["seat_tube_top"], n["bb"]))
    u = unit(sub(n["tt_ht"], n["st_tt"]))
    theta = theta_between(u, seat_axis)
    edge = math.asin(14.3 / 20.0)
    meeting = [2 * math.pi * k / BRUTE for k in range(BRUTE)
               if abs(20.0 * math.sin(2 * math.pi * k / BRUTE)) < 14.3]
    long_a = min(d(phi, 20.0, 14.3, theta) for phi in meeting + [edge, math.pi - edge,
                                                                  math.pi + edge, -edge])
    seat = math.dist(n["st_tt"], n["tt_ht"])
    head_axis = unit(sub(n["head_tube_top"], n["head_tube_bottom"]))
    theta_b = theta_between(unit(sub(n["st_tt"], n["tt_ht"])), head_axis)
    meeting_b = [2 * math.pi * k / BRUTE for k in range(BRUTE)
                 if abs(20.0 * math.sin(2 * math.pi * k / BRUTE)) < 18.0]
    edge_b = math.asin(18.0 / 20.0)
    long_b = min(d(phi, 20.0, 18.0, theta_b) for phi in meeting_b + [
        edge_b, math.pi - edge_b, math.pi + edge_b, -edge_b])
    assert rows["Top tube"].cut == pytest.approx(seat - long_a - long_b, abs=1e-3)


def test_parallel_tube_has_no_miter():
    with pytest.raises(ValueError, match="parallel"):
        miter((1.0, 0.0, 0.0), (1.0, 0.0, 0.0), 8.0, 14.3)


# ---- the twist -----------------------------------------------------------------------------


def test_twist_between_receivers_a_quarter_turn_apart():
    """Receivers in planes at right angles round the tube's axis: 90 degrees."""
    r, R = 8.0, 14.3
    t = math.radians(70.0)
    a = miter((1.0, 0.0, 0.0), (math.cos(t), 0.0, math.sin(t)), r, R)  # in the x-z plane
    b = miter((-1.0, 0.0, 0.0), (-math.cos(t), math.sin(t), 0.0), r, R)  # in the x-y plane
    assert abs(twist(a, b, (1.0, 0.0, 0.0))) == pytest.approx(90.0, abs=0.05)


def test_twist_of_receivers_in_one_plane_is_zero_or_half_a_turn():
    r, R = 11.1, 19.0
    t = math.radians(70.0)
    a = miter((1.0, 0.0, 0.0), (math.cos(t), 0.0, math.sin(t)), r, R)
    same = miter((-1.0, 0.0, 0.0), (-math.cos(t), 0.0, math.sin(t)), r, R)
    flipped = miter((-1.0, 0.0, 0.0), (-math.cos(t), 0.0, -math.sin(t)), r, R)
    assert twist(a, same, (1.0, 0.0, 0.0)) % 180.0 == pytest.approx(0.0, abs=0.05)
    assert twist(a, flipped, (1.0, 0.0, 0.0)) % 180.0 == pytest.approx(0.0, abs=0.05)


@pytest.mark.parametrize("layout", ["diamond", "hellenic"])
def test_planar_main_triangle_twist(layout):
    """The main triangle is in the mid-plane, so both miters of the top tube, on the seat
    tube and the head tube, are in one plane: 0 or 180. The down tube's, on the BB shell
    (whose axis is square to the plane) and the head tube, are a quarter turn apart: 90."""
    _, _, rows = rows_of(layout=layout)
    assert rows["Top tube"].twist in (0.0, 180.0), rows["Top tube"].twist
    assert rows["Down tube"].twist == 90.0


def test_twist_is_only_for_tubes_mitered_at_both_ends():
    _, _, rows = rows_of()
    for name, row in rows.items():
        assert (row.twist is not None) == (name in ("Top tube", "Down tube")), name


# ---- the default design, by hand ----------------------------------------------------------


def test_default_rows_in_order():
    _, _, rows = rows_of()
    assert list(rows) == ["Seat tube", "Top tube", "Down tube", "Head tube", "Chainstay",
                          "Seat stay", "Fork blade", "Steerer"]
    assert [r.qty for r in rows.values()] == [1, 1, 1, 1, 2, 2, 2, 1]
    assert [r.size for r in rows.values()] == [
        "Ø28.6×0.9", "Ø28.6×0.8", "Ø31.8×0.9", "Ø36.0×1.0", "Ø22.2→16.0×0.8",
        "Ø16.0→12.5×0.8", "Ø25.4×0.9", "Ø28.6×2.0"]
    assert [r.taper for r in rows.values()] == [
        "—", "—", "—", "—", "dropout over 250.0 mm", "dropout over 300.0 mm", "—", "—"]
    assert [r.bends for r in rows.values()] == [()] * 8


def test_default_ends():
    _, _, rows = rows_of()
    ends = {name: (r.end_a, r.end_b) for name, r in rows.items()}
    assert ends["Head tube"] == ("square", "square")
    assert ends["Steerer"] == ("square", "square")
    assert ends["Fork blade"] == ("square at tang", "square")
    assert ends["Seat stay"] == ("square at tang", "cap 0.0°")
    assert ends["Seat tube"] == ("miter 90.0° to Ø38.0", "square")  # square to the BB shell
    assert ends["Down tube"][0] == "miter 90.0° to Ø38.0"
    for name, a, b in (("Down tube", None, "Ø36.0"), ("Top tube", "Ø28.6", "Ø36.0")):
        for end, receiver in ((ends[name][0], a), (ends[name][1], b)):
            if receiver is not None:
                assert end.startswith("miter ") and end.endswith(f"° to {receiver}")
    assert ends["Chainstay"][0] == "square at tang"
    assert ends["Chainstay"][1].endswith("° to Ø38.0")


def test_miter_angle_is_the_angle_between_the_tube_and_the_receiver():
    frame, _, rows = rows_of()
    n = frame.nodes
    head = unit(sub(n["head_tube_top"], n["head_tube_bottom"]))
    down = unit(sub(n["dt_ht"], n["bb"]))
    cosine = abs(sum(a * b for a, b in zip(down, head)))
    assert rows["Down tube"].end_b == f"miter {math.degrees(math.acos(cosine)):.1f}° to Ø36.0"
    seat = unit(sub(n["seat_tube_top"], n["bb"]))
    top = unit(sub(n["tt_ht"], n["st_tt"]))
    cosine = abs(sum(a * b for a, b in zip(top, seat)))
    assert rows["Top tube"].end_a == f"miter {math.degrees(math.acos(cosine)):.1f}° to Ø28.6"


def test_default_cut_lengths_by_hand():
    frame, _, rows = rows_of()
    n = frame.nodes
    seat_axis = unit(sub(n["seat_tube_top"], n["bb"]))
    head_axis = unit(sub(n["head_tube_top"], n["head_tube_bottom"]))
    dist = math.dist

    # The seat tube is square to the shell: its long point is sqrt(19^2 - 14.3^2) from bb.
    seat = dist(n["bb"], n["seat_tube_top"]) - math.sqrt(19.0 ** 2 - 14.3 ** 2)
    assert rows["Seat tube"].cut == pytest.approx(seat, abs=1e-3)
    assert rows["Seat tube"].cc == pytest.approx(dist(n["bb"], n["seat_tube_top"]), abs=1e-9)

    top = (dist(n["st_tt"], n["tt_ht"])
           - hand_long(frame, "top_tube", "st_tt", seat_axis, 14.3, 14.3)
           - hand_long(frame, "top_tube", "tt_ht", head_axis, 14.3, 18.0))
    assert rows["Top tube"].cut == pytest.approx(top, abs=1e-3)

    down = (dist(n["bb"], n["dt_ht"]) - math.sqrt(19.0 ** 2 - 15.9 ** 2)
            - hand_long(frame, "down_tube", "dt_ht", head_axis, 15.9, 18.0))
    assert rows["Down tube"].cut == pytest.approx(down, abs=1e-3)

    for name, cut in (("Head tube", dist(n["head_tube_bottom"], n["head_tube_top"])),
                      ("Steerer", dist(n["crown_race"], n["steerer_top"]))):
        assert rows[name].cut == pytest.approx(cut, abs=1e-9)
        assert rows[name].cc == pytest.approx(cut, abs=1e-9)

    # The stays: from the tang, 35 and 30 mm in from the dropout node.
    chain = (dist(n["cs_bb_l"], n["cs_dropout_l"]) - TANG["chainstay"]
             - hand_long(frame, "chainstay_l", "cs_bb_l", Y_AXIS, 11.1, 19.0))
    assert rows["Chainstay"].cut == pytest.approx(chain, abs=1e-3)
    assert rows["Chainstay"].cc == pytest.approx(dist(n["cs_bb_l"], n["cs_dropout_l"]),
                                                 abs=1e-9)
    # The capped stay at angle 0 ends square at the node, and its outer side is outside the
    # seat tube (centers 14.3 from the mid-plane, the seat tube's radius): the farthest
    # material is at the node.
    assert rows["Seat stay"].cut == pytest.approx(
        dist(n["ss_top_l"], n["ss_dropout_l"]) - TANG["seat_stay"], abs=1e-3)
    assert rows["Fork blade"].cut == pytest.approx(
        dist(n["fork_crown_l"], n["fork_dropout_l"]) - TANG["fork_blade"], abs=1e-9)


@pytest.mark.parametrize("angle", [20.0, -15.0])
def test_capped_stay_reaches_its_cap_plane_farthest_point(angle):
    """The cap plane's farthest point is (OD/2) tan|angle| past the node (OD 16 at the top,
    the corner outside the seat tube): added to the length."""
    frame, _, rows = rows_of(ss_cap_angle=angle)
    n = frame.nodes
    assert rows["Seat stay"].end_b == f"cap {angle:.1f}°"
    chord = math.dist(n["ss_top_l"], n["ss_dropout_l"])
    assert rows["Seat stay"].cut == pytest.approx(
        chord - 30.0 + 8.0 * math.tan(math.radians(abs(angle))), abs=2e-3)


def test_butted_stay_ends_square():
    """A butted top is square at its node (FR-5a): End B says so, whatever its receiver."""
    _, _, rows = rows_of(ss_top_style="butted", ss_cap_angle=25.0)
    assert rows["Seat stay"].end_b == "square"
    _, _, hell = rows_of(layout="hellenic", ss_top_style="butted")
    assert hell["Seat stay"].end_b == "square"


def test_butted_stay_cut_is_its_tip():
    frame, _, rows = rows_of(ss_top_style="butted", ss_cap_angle=25.0)
    n = frame.nodes
    assert rows["Seat stay"].cut == pytest.approx(
        math.dist(n["ss_top_l"], n["ss_dropout_l"]) - 30.0, abs=1e-3)  # the cap angle is ignored


# ---- Review focus 1: a tapered or flared receiver ------------------------------------------


@pytest.mark.parametrize("taper_od", [24.0, 34.0])  # tapered, and flared
def test_receiver_radius_is_the_local_one(taper_od):
    """The seat tube's diameter at st_tt, a few mm from its top (the taper's end): the taper
    od + (od - taper od) x s / 200. The top tube (22 mm, narrower than either) miters to it."""
    changes = dict(top_tube_od=22.0, seat_tube_taper_end="top", seat_tube_taper_od=taper_od,
                   seat_tube_taper_length=200.0)
    frame, _, rows = rows_of(**changes)
    n = frame.nodes
    s = math.dist(n["seat_tube_top"], n["st_tt"])
    local = taper_od + (28.6 - taper_od) * s / 200.0
    assert rows["Top tube"].end_a.endswith(f"° to Ø{local:.1f}")
    seat_axis = unit(sub(n["seat_tube_top"], n["bb"]))
    head_axis = unit(sub(n["head_tube_top"], n["head_tube_bottom"]))
    top = (math.dist(n["st_tt"], n["tt_ht"])
           - hand_long(frame, "top_tube", "st_tt", seat_axis, 11.0, local / 2)
           - hand_long(frame, "top_tube", "tt_ht", head_axis, 11.0, 18.0))
    assert rows["Top tube"].cut == pytest.approx(top, abs=1e-3)
    straight = rows_of(top_tube_od=22.0)[2]["Top tube"].cut  # the local radius matters
    assert abs(rows["Top tube"].cut - straight) > 0.05


def test_head_tube_taper_gives_the_down_tubes_receiver_radius():
    changes = dict(head_tube_taper_end="bottom", head_tube_taper_od=30.0,
                   head_tube_taper_length=80.0)
    frame, _, rows = rows_of(**changes)
    n = frame.nodes
    s = math.dist(n["head_tube_bottom"], n["dt_ht"])
    local = 30.0 + 6.0 * s / 80.0
    assert 30.0 < local < 36.0
    assert rows["Down tube"].end_b.endswith(f"° to Ø{local:.1f}")
    head_axis = unit(sub(n["head_tube_top"], n["head_tube_bottom"]))
    down = (math.dist(n["bb"], n["dt_ht"]) - math.sqrt(19.0 ** 2 - 15.9 ** 2)
            - hand_long(frame, "down_tube", "dt_ht", head_axis, 15.9, local / 2))
    assert rows["Down tube"].cut == pytest.approx(down, abs=1e-3)


def test_tube_radius_at_its_mitered_end_is_the_tapered_one():
    """A chainstay tapering at the BB end: its radius there is the taper's."""
    changes = dict(chainstay_taper_end="bb", chainstay_taper_od=16.0)
    frame, _, rows = rows_of(**changes)
    n = frame.nodes
    assert rows["Chainstay"].size == "Ø22.2→16.0×0.8"
    assert rows["Chainstay"].taper == "bb over 250.0 mm"
    chain = (math.dist(n["cs_bb_l"], n["cs_dropout_l"]) - 35.0
             - hand_long(frame, "chainstay_l", "cs_bb_l", Y_AXIS, 8.0, 19.0))
    assert rows["Chainstay"].cut == pytest.approx(chain, abs=1e-3)


# ---- Review focus 2: a bent stay -----------------------------------------------------------

BENT = dict(chainstay_bend1_offset=12.0, seat_stay_bend1_offset=-10.0,
            seat_stay_bend2_offset=8.0, fork_blade_bend1_offset=15.0)


def test_bent_stay_is_developed_from_the_tang():
    frame, _, rows = rows_of(**BENT)
    n = frame.nodes
    for name, tube in (("Chainstay", "chainstay_l"), ("Seat stay", "seat_stay_l"),
                       ("Fork blade", "fork_blade_l")):
        t = next(t for t in frame.tubes if t.name == tube)
        developed = path_of(n, t).length
        assert developed > math.dist(n[t.start], n[t.end]) + 0.01  # it really is bent
        assert rows[name].cc == pytest.approx(developed, abs=1e-9)
        assert rows[name].end_a == "square at tang"
    seat = frame.numbers["tube_length:seat_stay_l"]
    assert rows["Seat stay"].cut == pytest.approx(seat - 30.0, abs=1e-3)  # capped at 0
    blade = next(t for t in frame.tubes if t.name == "fork_blade_l")
    assert rows["Fork blade"].cut == pytest.approx(path_of(n, blade).length - 30.0, abs=1e-9)
    # The chainstay's miter is along its end leg at the BB, not the chord.
    t = next(t for t in frame.tubes if t.name == "chainstay_l")
    theta = theta_between(leg_direction(n, t, at_dropout=False), Y_AXIS)
    chain = path_of(n, t).length - 35.0 - long_short(11.1, 19.0, theta)[0]
    assert rows["Chainstay"].cut == pytest.approx(chain, abs=1e-3)


def test_bends_are_the_bend_tables():
    frame, _, rows = rows_of(**BENT)
    table = {}
    for row in bend_rows(frame):
        table.setdefault(row.tube, []).append((row.arc_start, row.arc_end))
    for name, tube in (("Chainstay", "chainstay_l"), ("Seat stay", "seat_stay_l"),
                       ("Fork blade", "fork_blade_l")):
        assert rows[name].bends == tuple(table[tube]), name
        assert all(a < b for a, b in rows[name].bends)
    assert len(rows["Seat stay"].bends) == 2
    text = cut_list_csv(list(rows.values()))
    seat = next(r for r in csv.DictReader(io.StringIO(text)) if r["Tube"] == "Seat stay")
    (a1, b1), (a2, b2) = table["seat_stay_l"]
    assert seat["Bends"] == f"{a1:.1f}–{b1:.1f}; {a2:.1f}–{b2:.1f}"


def test_a_straight_tube_lists_no_bends():
    _, _, rows = rows_of(seat_stay_bend1_offset=-10.0)
    assert len(rows["Seat stay"].bends) == 1
    assert rows["Chainstay"].bends == ()


# ---- Review focus 3: Hellenic --------------------------------------------------------------


def test_hellenic_stays_meet_the_top_tube():
    frame, _, rows = rows_of(layout="hellenic")
    n = frame.nodes
    assert rows["Seat stay"].end_b == "cap 0.0°"
    assert rows["Seat stay"].cut == pytest.approx(
        math.dist(n["ss_top_l"], n["ss_dropout_l"]) - 30.0, abs=1e-3)
    assert rows["Seat tube"].end_b == "square"  # the seat tube's top is free here too


# ---- Review focus 4: plate dropouts --------------------------------------------------------


def test_plate_dropouts_end_at_their_nodes():
    frame, _, rows = rows_of(rear_dropout="plate", front_dropout="plate")
    n = frame.nodes
    assert rows["Chainstay"].end_a == "square"
    assert rows["Seat stay"].end_a == "square"
    assert rows["Fork blade"].end_a == "square"
    assert rows["Seat stay"].cut == pytest.approx(
        math.dist(n["ss_top_l"], n["ss_dropout_l"]), abs=1e-3)  # no tang to take off
    assert rows["Fork blade"].cut == pytest.approx(
        math.dist(n["fork_crown_l"], n["fork_dropout_l"]), abs=1e-9)
    chain = (math.dist(n["cs_bb_l"], n["cs_dropout_l"])
             - hand_long(frame, "chainstay_l", "cs_bb_l", Y_AXIS, 11.1, 19.0))
    assert rows["Chainstay"].cut == pytest.approx(chain, abs=1e-3)


def test_only_a_rear_plate_changes_the_rear_stays():
    _, _, rows = rows_of(rear_dropout="plate")
    assert rows["Chainstay"].end_a == "square"
    assert rows["Fork blade"].end_a == "square at tang"


# ---- the CSV -------------------------------------------------------------------------------


def test_csv_header_and_round_trip():
    _, _, rows = rows_of(**BENT)
    text = cut_list_csv(list(rows.values()))
    assert text.splitlines()[0] == (
        "Tube,Qty,Size,Taper,C-C (mm),Cut length (mm),End A,End B,Twist (deg),Bends")
    assert list(HEADER) == text.splitlines()[0].split(",")
    parsed = list(csv.reader(io.StringIO(text)))
    assert len(parsed) == 1 + 8
    assert all(len(line) == 10 for line in parsed)
    by_tube = {line[0]: line for line in parsed[1:]}
    top, row = by_tube["Top tube"], rows["Top tube"]
    assert top[1:] == ["1", "Ø28.6×0.8", "—", f"{row.cc:.1f}", f"{row.cut:.1f}", row.end_a,
                       row.end_b, f"{row.twist:.1f}", "—"]
    assert by_tube["Seat tube"][8] == "—"
    assert by_tube["Chainstay"][2] == "Ø22.2→16.0×0.8"
    assert by_tube["Chainstay"][3] == "dropout over 250.0 mm"
    assert by_tube["Chainstay"][1] == "2"
    assert "–" in by_tube["Chainstay"][9] and "; " in by_tube["Seat stay"][9]
    assert all(len(line[4].split(".")[1]) == 1 for line in parsed[1:])  # one decimal


def test_a_negative_zero_is_not_printed():
    row = CutRow("Top tube", 1, "Ø28.6×0.8", "—", -0.04, 100.0, "square", "square", 0.0, ())
    assert cut_list_csv([row]).splitlines()[1].split(",")[4] == "0.0"


def test_csv_of_no_rows_is_the_header():
    assert cut_list_csv([]).splitlines() == [",".join(HEADER)]


# ---- the joint table -----------------------------------------------------------------------


def test_golden_argmax_is_shared_and_public():
    from sabcad.search import golden_argmax
    assert golden_argmax(lambda x: -(x - 0.3) ** 2, 0.0, 1.0) == pytest.approx(0.3, abs=1e-9)
    import sabcad.stay_tops as stay_tops
    assert not hasattr(stay_tops, "_golden_argmax")


def test_the_joint_table_is_in_the_core():
    assert joints.MITERS["down_tube"] == (("bb", "bb_shell"), ("dt_ht", "head_tube"))
    assert joints.MITERS["seat_stay_l"] == (("ss_top_l", "stay receiver"),)
    assert set(joints.MITERS) == {"seat_tube", "down_tube", "top_tube", "chainstay_l",
                                  "chainstay_r", "seat_stay_l", "seat_stay_r"}


def test_the_joint_table_needs_no_pythonscad():
    code = ("import sys; import sabcad.joints, sabcad.cutlist; "
            "assert 'pythonscad' not in sys.modules")
    subprocess.run([sys.executable, "-I", "-c", code], check=True, cwd=REPO,
                   env={"PYTHONPATH": str(REPO)})


@pytest.mark.pythonscad
def test_the_3d_code_uses_the_core_table():
    """The STL itself is pinned by test_curve_3d's SHA-256 digests."""
    from sabcad_3d import solids
    assert solids.MITERS is joints.MITERS
