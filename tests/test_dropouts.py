# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Dropout shape tests (PRD FR-11: styles, tube ends, tang radius, convex pieces)."""

import math

import pytest

from dropout_frames import STRAIGHT_STAYS, frame, values
from sabcad import dropouts
from sabcad.convex import clip_inside, hull, inside
from sabcad.dropouts import (
    DROPOUT_STYLES, Disc, direction, drawing_facets, dropout_shape, hidden_limit,
    hidden_by, outline_segments, shape_polygons, slot_segment, tang_circle, tang_radius,
    tube_end)

OLD = {"rear": 135.0, "front": 100.0}  # the default O.L.D.s
T = 6.0  # the default plate thickness

# The reference tube ends at the defaults, left side (x, y, z), diamond and Hellenic.
REF_ENDS = {"chainstay_l": (-379.86, 66.32, 64.21),
            "seat_stay_l": (-397.46, 67.03, 94.70),
            "fork_blade_l": (581.36, 51.54, 97.16)}
HELLENIC_SEAT_STAY = (-394.42, 67.60, 92.43)
REF_RADII = {"chainstay_l": 7.77, "seat_stay_l": 4.30, "fork_blade_l": 8.89}


def _old(tube):
    return OLD["front" if tube.startswith("fork") else "rear"]


def test_constants():
    """FR-11 table: every constant, as literals."""
    assert dropouts.HANGER_EYE == 25.0
    assert dropouts.HANGER_DEG == -30.0
    assert dropouts.HANGER_BOSS_R == 8.0
    assert dropouts.HANGER_HOLE_D == 10.0
    assert dropouts.SLOT_RUN == 100.0
    assert dropouts.TANG_DISTANCE == {"chainstay": 35.0, "seat_stay": 30.0,
                                      "fork_blade": 30.0}
    assert dropouts.TANG_OD_FRACTION == 0.35
    assert dropouts.TANG_MIN_R == 2.0
    assert dropouts.HIDDEN_MARGIN == 0.2
    assert dropouts.DRAWING_TOLERANCE == 0.005
    assert dropouts.TANG_TUBES == {"rear": ("chainstay", "seat_stay"),
                                   "front": ("fork_blade",)}
    rows = {key: (s.slot_width, s.slot_deg, s.travel, s.boss_r, s.hanger)
            for key, s in DROPOUT_STYLES.items()}
    assert rows == {("rear", "vertical_hanger"): (10.0, 15.0, 0.0, 12.0, True),
                    ("rear", "vertical"): (10.0, 15.0, 0.0, 12.0, False),
                    ("rear", "track"): (10.0, -90.0, 20.0, 12.0, False),
                    ("front", "vertical"): (9.0, 30.0, 0.0, 11.0, False)}


def test_hanger_clear_of_slot():
    """FR-11: the hanger eye is 45 degrees from the slot, its boss 4.68 mm clear."""
    style = DROPOUT_STYLES[("rear", "vertical_hanger")]
    assert style.slot_deg - dropouts.HANGER_DEG == 45.0
    clearance = 25 * math.sin(math.radians(45)) - 5 - 8
    assert clearance == pytest.approx(4.68, abs=0.005)
    # and the built shape agrees: the eye's distance from the slot's line.
    f = frame()
    shape = dropout_shape("rear", "vertical_hanger", "r", f, old=135.0, thickness=T)
    (a, b), eye = slot_segment("rear", "vertical_hanger", f), shape.cutouts[1][0].center
    ux, uz = direction(15.0)
    dist = abs((eye[0] - a[0]) * uz - (eye[1] - a[1]) * ux)
    assert dist - 5 - 8 == pytest.approx(4.68, abs=0.005)


def test_direction():
    """FR-11: side-view angles from straight down, + forward."""
    assert direction(0.0) == pytest.approx((0.0, -1.0))
    assert direction(90.0) == pytest.approx((1.0, 0.0))
    assert direction(-90.0) == pytest.approx((-1.0, 0.0))


@pytest.mark.parametrize("tube", REF_ENDS)
def test_tube_ends_at_defaults(tube):
    """FR-11: the tube end is the dropout node + d.u; the right side mirrors the left."""
    f = frame()
    x, y, z = REF_ENDS[tube]
    assert tube_end(f, tube) == pytest.approx((x, y, z), abs=0.01)
    assert tube_end(f, tube[:-1] + "r") == pytest.approx((x, -y, z), abs=0.01)


def test_tube_end_hellenic_seat_stay():
    """FR-11: the Hellenic seat stay's tube end."""
    f = frame(layout="hellenic")
    assert tube_end(f, "seat_stay_l") == pytest.approx(HELLENIC_SEAT_STAY, abs=0.01)


def _derived_radius(f, tube, d):
    """FR-11 from the inputs: the tang radius is min(0.35 x OD, hidden limit), at least the
    minimum, with the OD at the tube's dropout end, where it stops (the default stays taper
    to their `*_taper_od` there, PRD 5.2) and the hidden limit from the end's offset from the
    plate's mid-plane and the axis's lean out of the side plane."""
    name = tube.removesuffix("_l")
    od = d[f"{name}_taper_od"] if d[f"{name}_taper_length"] > 0 else d[f"{name}_od"]
    t = next(t for t in f.tubes if t.name == tube)
    node, far = f.nodes[t.end], f.nodes[t.start]
    k = abs(far[1] - node[1]) / math.dist(node, far)
    offset = abs(abs(tube_end(f, tube)[1]) - dropouts.plate_mid(_old(tube), T))
    return max(dropouts.TANG_MIN_R, min(dropouts.TANG_OD_FRACTION * od,
                                        hidden_limit(od, offset, T, k)))


def test_tang_radius_at_defaults():
    """FR-11: 0.35 x OD for the chainstay and blade, the hidden limit for the seat stay.
    The default stays taper, so their radius follows the diameter at the tang (derived from
    the default inputs); the straight twin keeps the reference radii."""
    f = frame()
    d = values()
    for tube in REF_RADII:
        assert tang_radius(f, tube, old=_old(tube), thickness=T) == pytest.approx(
            _derived_radius(f, tube, d), abs=1e-9)
    # the stays' end diameters are the new ones: 16.0 and 12.5 are what the radii follow
    assert d["chainstay_taper_od"] == 16.0 and d["seat_stay_taper_od"] == 12.5
    assert tang_radius(f, "chainstay_l", old=135.0, thickness=T) < REF_RADII["chainstay_l"]
    straight = frame(**STRAIGHT_STAYS)
    for tube, r in REF_RADII.items():
        assert tang_radius(straight, tube, old=_old(tube), thickness=T) == pytest.approx(
            r, abs=0.01)
    hellenic = frame(layout="hellenic", **STRAIGHT_STAYS)
    assert tang_radius(hellenic, "seat_stay_l", old=135.0, thickness=T) == \
        pytest.approx(5.07, abs=0.01)
    hellenic = frame(layout="hellenic")
    assert tang_radius(hellenic, "seat_stay_l", old=135.0, thickness=T) == pytest.approx(
        _derived_radius(hellenic, "seat_stay_l", values(layout="hellenic")), abs=1e-9)


def test_hidden_limit_by_hand():
    """FR-11: sqrt(R^2 - a^2/(1-k^2)), R = 8 - 0.2, a = 3.45 + 3, by hand 4.32."""
    assert hidden_limit(16, 3.45, 6, 0.1151) == pytest.approx(4.32, abs=0.01)


def test_hidden_limit_never_raises_and_is_zero_when_nothing_fits():
    """FR-11, FR-5: an axis in the plate's plane (k >= 1, also by float error) or an outer
    surface with no room (OD/2 - 0.2 <= 0) hides no radius: 0.0, never an error."""
    assert hidden_limit(16, 3.45, 6, 1.0) == 0.0
    assert hidden_limit(16, 3.45, 6, 1.0000000000000002) == 0.0
    assert hidden_limit(16, 0.0, 0.0, 1.0) == 0.0
    assert hidden_limit(16, 3.45, 6, 0.999999) == 0.0  # a is huge against 1 - k^2
    assert hidden_limit(0.4, 0.0, 0.0, 0.0) == 0.0  # R = 0
    assert hidden_limit(0.2, 0.0, 0.0, 0.0) == 0.0  # R < 0, squared would be positive
    assert hidden_limit(16, 3.45, 6, 0.1151) == pytest.approx(4.32, abs=0.01)


def test_tang_radius_floor_never_raises():
    """FR-11, FR-5: a thick plate on a thin stay has no hidden radius (0.0); the tang is
    then 2.0 mm, with no math domain error."""
    kw = {"seat_stay_od": 10.0, "dropout_thickness": 20.0}
    assert hidden_limit(10.0, 0.0, 20.0, 0.0) == 0.0
    f = frame(**kw)
    assert tang_radius(f, "seat_stay_l", old=135.0, thickness=20.0) == 2.0


def test_slot_segment():
    """FR-11 table: the slot's closed end and its run, at the defaults."""
    f = frame()
    rx, _, rz = f.nodes["rear_axle"]
    fx, _, fz = f.nodes["front_axle"]
    s, e = slot_segment("rear", "vertical_hanger", f)
    assert s == pytest.approx((rx, rz), abs=1e-9)
    # 100 sin 15 = 25.881904510, 100 cos 15 = 96.592582629 (literals, not the formula)
    assert (e[0] - rx, e[1] - rz) == pytest.approx((25.881904510, -96.592582629), abs=1e-9)
    s, e = slot_segment("rear", "track", f)
    assert s == pytest.approx((rx + 10, rz), abs=1e-9)
    assert e == pytest.approx((rx - 90, rz), abs=1e-9)
    s, e = slot_segment("front", "vertical", f)
    assert s == pytest.approx((fx, fz), abs=1e-9)
    # 100 sin 30 = 50, 100 cos 30 = 86.602540378
    assert (e[0] - fx, e[1] - fz) == pytest.approx((50.0, -86.602540378), abs=1e-9)


def test_tang_circle_at_defaults():
    """FR-11: the tang circle is centered on the tube end's side projection; its radius is
    the tang radius (derived for the default, tapered stays; the straight twin keeps the
    reference radii)."""
    f = frame()
    straight = frame(**STRAIGHT_STAYS)
    for tube, (x, _, z) in REF_ENDS.items():
        disc = tang_circle(f, tube, old=_old(tube), thickness=T)
        assert disc.center == pytest.approx((x, z), abs=0.01)
        assert disc.r == pytest.approx(_derived_radius(f, tube, values()), abs=1e-9)
        disc = tang_circle(straight, tube, old=_old(tube), thickness=T)
        assert disc.center == pytest.approx((x, z), abs=0.01)
        assert disc.r == pytest.approx(REF_RADII[tube], abs=0.01)


def _centers(hull_):
    return [d.center for d in hull_]


def test_shape_pieces():
    """FR-11 table: pieces and cut-outs per style."""
    f = frame()
    rx, _, rz = f.nodes["rear_axle"]
    fx, _, fz = f.nodes["front_axle"]

    def make(end, style, side):
        return dropout_shape(end, style, side, f, old=OLD[end], thickness=T)

    right = make("rear", "vertical_hanger", "r")
    assert (len(right.pieces), len(right.cutouts)) == (4, 2)
    assert right.cutouts[1][0].r == 5.0
    left = make("rear", "vertical_hanger", "l")
    assert (len(left.pieces), len(left.cutouts)) == (3, 1)
    for side in "lr":
        shape = make("rear", "vertical", side)
        assert (len(shape.pieces), len(shape.cutouts)) == (3, 1)
        assert shape.pieces[0][0].r == 12.0
    body = make("rear", "vertical", "l").pieces[0]
    assert len(body) == 1 and body[0].center == pytest.approx((rx, rz))

    track = make("rear", "track", "r")
    assert (len(track.pieces), len(track.cutouts)) == (3, 1)
    assert [c for p in sorted(_centers(track.pieces[0])) for c in p] == pytest.approx(
        [rx - 10, rz, rx + 10, rz])
    assert all(d.r == 12.0 for d in track.pieces[0])
    slot = track.cutouts[0]
    assert slot[0].center == pytest.approx((rx + 10, rz))
    assert slot[1].center == pytest.approx((rx - 90, rz))

    front = make("front", "vertical", "l")
    assert (len(front.pieces), len(front.cutouts)) == (2, 1)
    assert front.pieces[0][0] == Disc((fx, fz), 11.0)
    assert [d.r for d in front.cutouts[0]] == [4.5, 4.5]
    assert slot_segment("front", "vertical", f)[0] == pytest.approx((fx, fz))


def test_every_piece_contains_the_body():
    """FR-11: each piece's discs include the body's, so the body is in every lobe."""
    f = frame()
    for end, style in DROPOUT_STYLES:
        for side in "lr":
            shape = dropout_shape(end, style, side, f, old=OLD[end], thickness=T)
            body = shape.pieces[0]
            assert all(set(body) <= set(piece) for piece in shape.pieces)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


@pytest.mark.parametrize("facets", [48, 112])
def test_shape_polygons_convex_ccw(facets):
    """FR-11: every polygon is convex and counter-clockwise, its vertices on its discs'
    circles, and every disc vertex inside or on its hull."""
    f = frame()
    for end, style in DROPOUT_STYLES:
        shape = dropout_shape(end, style, "r", f, old=OLD[end], thickness=T)
        pieces, cutouts = shape_polygons(shape, facets)
        for hulls, polys in ((shape.pieces, pieces), (shape.cutouts, cutouts)):
            assert len(hulls) == len(polys)
            for discs, poly in zip(hulls, polys):
                n = len(poly)
                for i in range(n):
                    assert _cross(poly[i], poly[(i + 1) % n], poly[(i + 2) % n]) > 0
                for p in poly:
                    assert any(abs(math.dist(p, d.center) - d.r) < 1e-9 for d in discs)
                for d in discs:
                    for i in range(facets):
                        a = 2 * math.pi * i / facets
                        v = (d.center[0] + d.r * math.cos(a), d.center[1] + d.r * math.sin(a))
                        assert all(_cross(poly[j], poly[(j + 1) % n], v) >= -1e-9
                                   for j in range(n))


def test_hull_degenerate_inputs():
    """FR-11 (the hull behind every piece): duplicates collapse, a single point is itself,
    two points are both, all-collinear points give the two ends."""
    assert hull([(1.0, 1.0), (1.0, 1.0), (1.0, 1.0)]) == [(1.0, 1.0)]
    assert hull([(1.0, 1.0)]) == [(1.0, 1.0)]
    assert hull([(2.0, 0.0), (0.0, 0.0)]) == [(0.0, 0.0), (2.0, 0.0)]
    assert hull([(0, 0), (1, 1), (2, 2), (3, 3), (1, 1)]) == [(0, 0), (3, 3)]
    assert hull([]) == []


def test_lobe_and_cutout_order():
    """FR-11: pieces are the body, a lobe per tube in TANG_TUBES order (chainstay before
    seat stay), then the hanger lobe, on the right rear only; cut-outs are the slot, then
    the eye hole."""
    f = frame()
    right = dropout_shape("rear", "vertical_hanger", "r", f, old=135.0, thickness=T)
    body = right.pieces[0]
    assert all(piece[:len(body)] == body for piece in right.pieces)
    cs = tang_circle(f, "chainstay_r", old=135.0, thickness=T)
    ss = tang_circle(f, "seat_stay_r", old=135.0, thickness=T)
    assert right.pieces[1][-1] == cs and right.pieces[2][-1] == ss
    assert right.pieces[3][-1].r == 8.0 and right.pieces[3][-1] != cs
    assert [d.r for d in right.cutouts[0]] == [5.0, 5.0]
    assert [len(c) for c in right.cutouts] == [2, 1]
    assert right.cutouts[1][0].r == 5.0
    left = dropout_shape("rear", "vertical_hanger", "l", f, old=135.0, thickness=T)
    assert [p[-1].r for p in left.pieces[1:]] == [cs.r, ss.r]
    assert len(left.cutouts) == 1


def test_disc_vertex_indexing():
    """FR-11: disc vertex i is at 360 i/facets from +x (inscribed, as PythonSCAD's circles):
    vertex 0 at (cx + r, cz), vertex facets/4 at (cx, cz + r). The polygon is a hull, so the
    vertices are looked up, not read by position."""
    shape = dropouts.Shape(((Disc((10.0, 20.0), 3.0),),), ())
    poly = shape_polygons(shape, 48)[0][0]
    assert len(poly) == 48
    assert any(p == pytest.approx((13.0, 20.0), abs=1e-9) for p in poly)
    assert any(p == pytest.approx((10.0, 23.0), abs=1e-9) for p in poly)
    assert any(p == pytest.approx((10.0 + 3 * math.cos(math.radians(7.5)),
                                   20.0 + 3 * math.sin(math.radians(7.5))), abs=1e-9)
               for p in poly)


def test_hull_monotone_chain():
    """FR-11 (the hull behind every piece): counter-clockwise, collinear points dropped."""
    square = [(0, 0), (2, 0), (2, 2), (0, 2), (1, 0), (1, 1), (2, 1)]
    assert hull(square) == [(0, 0), (2, 0), (2, 2), (0, 2)]


def test_drawing_facets():
    """FR-11, FR-22: the fewest facets (a multiple of 4) within 0.005 mm of the arc."""
    assert drawing_facets(12.0) == 112
    assert 12.0 * (1 - math.cos(math.pi / 112)) <= 0.005
    assert 12.0 * (1 - math.cos(math.pi / 108)) > 0.005


def test_plate_has_no_shape():
    """FR-11: `plate` is the unchanged block; unknown ends, styles and sides are errors."""
    f = frame()
    with pytest.raises(ValueError):
        dropout_shape("rear", "plate", "l", f, old=135.0, thickness=T)
    with pytest.raises(ValueError):
        dropout_shape("front", "plate", "l", f, old=100.0, thickness=T)
    with pytest.raises(ValueError):
        dropout_shape("middle", "vertical", "l", f, old=100.0, thickness=T)
    with pytest.raises(ValueError):
        dropout_shape("front", "track", "l", f, old=100.0, thickness=T)
    with pytest.raises(ValueError):
        dropout_shape("front", "vertical", "x", f, old=100.0, thickness=T)


# --- The 2D outline (FR-19, FR-22) ---


def _poly(*discs, facets=112):
    """The convex polygon of a hull of discs, counter-clockwise."""
    return shape_polygons(dropouts.Shape((tuple(discs),), ()), facets)[0][0]


def _length(segments):
    return sum(math.dist(a, b) for a, b in segments)


def _perimeter(polygon):
    return _length(zip(polygon, polygon[1:] + polygon[:1]))


def _overlap(s, t):
    """The length of the part two segments share along one line (0 when not collinear)."""
    (ax, ay), (bx, by) = s
    d = math.dist(s[0], s[1])
    ux, uy = (bx - ax) / d, (by - ay) / d
    if any(abs((p[0] - ax) * uy - (p[1] - ay) * ux) > 1e-7 for p in t):
        return 0.0
    lo, hi = sorted((p[0] - ax) * ux + (p[1] - ay) * uy for p in t)
    return max(0.0, min(d, hi) - max(0.0, lo))


def _assert_no_overlap(segments):
    for i, s in enumerate(segments):
        assert math.dist(*s) >= 1e-9
        for t in segments[i + 1:]:
            assert _overlap(s, t) <= 1e-9, (s, t)


def test_one_disc_outline():
    """FR-19: one disc is a closed ring of `facets` segments."""
    for facets in (48, 112):
        ring = outline_segments([_poly(Disc((3.0, 4.0), 12.0), facets=facets)], [])
        assert len(ring) == facets
        ends = sorted(p for seg in ring for p in seg)
        assert all(ends[i] == pytest.approx(ends[i + 1]) for i in range(0, 2 * facets, 2))
        assert len(set(ends)) == facets  # every vertex is shared by exactly two segments


def test_shared_disc_drawn_once():
    """FR-19: a body hull(D0) and a lobe hull(D0, D1) draw the shared disc's arc once, so
    the outline is the perimeter of hull(D0, D1)."""
    d0, d1 = Disc((0.0, 0.0), 12.0), Disc((40.0, 15.0), 6.0)
    out = outline_segments([_poly(d0), _poly(d0, d1)], [])
    keys = [tuple(sorted(seg)) for seg in out]
    assert len(set(keys)) == len(keys)
    assert _length(out) == pytest.approx(_perimeter(_poly(d0, d1)), abs=1e-9)
    _assert_no_overlap(out)


def test_tangent_pieces():
    """FR-19: two pieces touching at one point draw both rings with no zero-length
    segment."""
    out = outline_segments([_poly(Disc((0.0, 0.0), 5.0)), _poly(Disc((10.0, 0.0), 5.0))], [])
    assert len(out) == 224
    assert all(math.dist(*seg) > 1e-6 for seg in out)


def test_slot_through_the_boss():
    """FR-19, FR-11: a boss r 12 minus a slot (width 10, run 100) from its center. The boss
    arc is outside the slot; the slot's edges are inside the boss, with its closed end; the
    mouth is 12 from the center."""
    n = 112
    out = outline_segments([_poly(Disc((0.0, 0.0), 12.0))],
                           [_poly(Disc((0.0, 0.0), 5.0), Disc((100.0, 0.0), 5.0))])
    slot = _poly(Disc((0.0, 0.0), 5.0), Disc((100.0, 0.0), 5.0))
    for a, b in out:
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert not inside(mid, slot)
    arc = [s for s in out if all(abs(math.dist(p, (0, 0)) - 12) < 1e-9 for p in s)]
    edges_ = [s for s in out if all(abs(abs(p[1]) - 5) < 1e-9 and p[0] > -1e-9 for p in s)]
    end = [s for s in out if all(abs(math.dist(p, (0, 0)) - 5) < 1e-9 for p in s)]
    # nothing else but the two arc pieces cut at the mouth
    assert len(out) == len(arc) + len(edges_) + len(end) + 2
    sagitta = 12 * (1 - math.cos(math.pi / n))
    assert len(edges_) == 2
    for s in edges_:
        far = max(s, key=lambda p: p[0])
        assert abs(math.dist(far, (0, 0)) - 12) <= sagitta
        assert min(s, key=lambda p: p[0])[0] == pytest.approx(0.0, abs=1e-9)
    assert len(end) == n // 2  # the closed-end semicircle, drawn once
    assert all(p[0] <= 1e-9 for s in end for p in s)
    assert _length(end) == pytest.approx(n / 2 * 2 * 5 * math.sin(math.pi / n), abs=1e-9)
    _assert_no_overlap(out)


def test_slot_through_body_and_lobe_drawn_once():
    """FR-19: a slot through a body hull(D0) and a lobe hull(D0, D1) draws its parts inside
    both once; no two segments overlap, and the slot edges total the slot's edges inside
    hull(D0, D1)."""
    d0, d1 = Disc((0.0, 0.0), 12.0), Disc((40.0, 6.0), 8.0)
    body, lobe = _poly(d0), _poly(d0, d1)
    slot = _poly(Disc((0.0, 0.0), 5.0), Disc((100.0, 0.0), 5.0))
    out = outline_segments([body, lobe], [slot])
    _assert_no_overlap(out)
    on_slot = [s for s in out if all(any(abs(_dist_to_polygon_edge(p, e)) < 1e-9
                                         for e in zip(slot, slot[1:] + slot[:1]))
                                     for p in s)]
    expected = sum(_length(clip_inside(a, b, lobe)) for a, b in zip(slot, slot[1:] + slot[:1]))
    assert _length(on_slot) == pytest.approx(expected, abs=1e-9)
    assert expected > 40.0  # the slot really runs through the lobe


def _dist_to_polygon_edge(p, edge):
    from sabcad.convex import point_segment_distance
    return point_segment_distance(p, *edge)


def test_coincident_boundary_counts_as_outside():
    """FR-19: a cut-out edge on a piece's edge is dropped; a piece edge on a cut-out's edge
    is kept."""
    piece = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    cutout = [(4.0, 0.0), (10.0, 0.0), (10.0, 4.0), (4.0, 4.0)]
    out = outline_segments([piece], [cutout])
    assert _length(out) == pytest.approx(40.0 + 6.0 + 4.0)
    assert ((0.0, 0.0), (10.0, 0.0)) in out and ((10.0, 0.0), (10.0, 10.0)) in out
    assert ((10.0, 4.0), (4.0, 4.0)) in out and ((4.0, 4.0), (4.0, 0.0)) in out
    assert len(out) == 6


def test_cutout_outside_every_piece_is_not_drawn():
    """FR-19: a cut-out edge is kept only inside some piece."""
    piece = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    far = [(20.0, 0.0), (30.0, 0.0), (30.0, 10.0), (20.0, 10.0)]
    assert len(outline_segments([piece], [far])) == 4


def test_overlapping_cutouts_draw_each_edge_outside_the_other():
    """FR-19: a cut-out's edges are kept outside the other cut-outs."""
    piece = [(0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0)]
    a = [(2.0, 2.0), (10.0, 2.0), (10.0, 10.0), (2.0, 10.0)]
    b = [(6.0, 6.0), (14.0, 6.0), (14.0, 14.0), (6.0, 14.0)]
    out = outline_segments([piece], [a, b])
    assert _length(out) == pytest.approx(80.0 + 2 * 24.0)  # the 4 sides of each, less 8 + 8
    _assert_no_overlap(out)


def test_hidden_by_band():
    """FR-22, FR-19: a segment crossing a rectangle keeps its two outside parts."""
    band = [(5.0, -1.0), (10.0, -1.0), (10.0, 1.0), (5.0, 1.0)]
    assert hidden_by([((0.0, 0.0), (20.0, 0.0))], [band]) == [
        ((0.0, 0.0), (5.0, 0.0)), ((10.0, 0.0), (20.0, 0.0))]
    assert hidden_by([((0.0, 5.0), (20.0, 5.0))], [band]) == [((0.0, 5.0), (20.0, 5.0))]
    assert hidden_by([((6.0, 0.0), (9.0, 0.0))], [band]) == []


def _key(p):
    return (round(p[0], 5), round(p[1], 5))


@pytest.mark.parametrize("side", "lr")
def test_every_style_outlines_cleanly(side):
    """FR-19, FR-11: for every style, the outline has no overlap or zero-length segment,
    no segment inside a cut-out or another piece, and is closed: every vertex is shared by
    exactly two segments."""
    f = frame()
    for end, style in DROPOUT_STYLES:
        shape = dropout_shape(end, style, side, f, old=OLD[end], thickness=T)
        n = drawing_facets(max(d.r for h in shape.pieces for d in h))
        pieces, cutouts = shape_polygons(shape, n)
        out = outline_segments(pieces, cutouts)
        _assert_no_overlap(out)
        for a, b in out:
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            assert not any(inside(mid, c) for c in cutouts), (end, style)
        count: dict = {}
        for seg in out:
            for p in seg:
                count[_key(p)] = count.get(_key(p), 0) + 1
        assert set(count.values()) == {2}, (end, style, side)


def test_eye_hole_is_a_whole_circle():
    """FR-19, FR-11: the hanger's eye hole is drawn as a full ring of its disc, so its
    boss does not cut into it."""
    f = frame()
    shape = dropout_shape("rear", "vertical_hanger", "r", f, old=135.0, thickness=T)
    n = drawing_facets(12.0)
    pieces, cutouts = shape_polygons(shape, n)
    eye = shape.cutouts[1][0]
    ring = [s for s in outline_segments(pieces, cutouts)
            if all(abs(math.dist(p, eye.center) - eye.r) < 1e-9 for p in s)]
    assert len(ring) == n
    left = dropout_shape("rear", "vertical_hanger", "l", f, old=135.0, thickness=T)
    lp, lc = shape_polygons(left, n)
    assert len(lc) == 1
