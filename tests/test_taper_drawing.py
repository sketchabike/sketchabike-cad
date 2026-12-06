# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Drawings follow each tube's taper (PRD FR-18, FR-19, FR-21).

The straight designs' views are compared with tests/fixtures/straight_views.json, written
from the code before tapers reached the drawings.
"""

import dataclasses
import json
import math
from pathlib import Path

import pytest

from dropout_frames import STRAIGHT_STAYS

from sabcad.drawing.primitives import Line
from sabcad.drawing.rear import rear_views
from sabcad.drawing.side import side_view
from straight import straight_defaults
from sabcad.solve import solve

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "straight_views.json"

# Straight designs: the defaults, a Hellenic layout, a track dropout, a plate dropout. The
# fixture was recorded at a seat stay offset of 25, then the default: pinned.
_OFFSET = {"seat_stay_offset": 25.0}
STRAIGHT = {"diamond": dict(_OFFSET), "hellenic": dict(_OFFSET, layout="hellenic"),
            "track": dict(_OFFSET, rear_dropout="track"),
            "plate": dict(_OFFSET, rear_dropout="plate")}


def _rear(frame, v):
    return rear_views(frame, rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
                      ss_top_style=v["ss_top_style"], ss_cap_angle=v["ss_cap_angle"],
                      rear_dropout=v["rear_dropout"])


def _views(values):
    v = dict(straight_defaults(), **values)
    frame = solve(v)
    return [side_view(frame, bb_shell_od=v["bb_shell_od"]), *_rear(frame, v)]


# The groups the fixture's drawing code did not have, or drew to the axle: the flat crown's
# outline (FR-18), and the true-length views' stay outlines, which begin at the tang since
# FR-19 (tests/test_stay_ends.py checks them). The rest of every view is compared whole.
NOT_RECORDED = ("OutlineCrown", "OutlineChainstayTrue", "OutlineSeatStayTrue")


def _recorded_groups(views: dict) -> dict:
    """`views` (name -> list of views as data) less the NOT_RECORDED groups."""
    for group in views.values():
        for view in group:
            view["items"] = [i for i in view["items"] if i.get("tag") not in NOT_RECORDED]
    return views


def straight_dump() -> dict:
    """Every view's items of the straight designs, as JSON-ready data, less the NOT_RECORDED
    groups."""
    return _recorded_groups({name: [dataclasses.asdict(view)
                                    for view in _views(dict(STRAIGHT_STAYS, **changes))]
                             for name, changes in STRAIGHT.items()})


def recorded_dump() -> dict:
    """The fixture's views, less the NOT_RECORDED groups."""
    return _recorded_groups(json.loads(FIXTURE.read_text()))


def _group(view, tag):
    [group] = [i for i in view.items if i.tag == tag]
    return group.items


def test_straight_outline_unchanged():
    """FR-18, FR-19: a design with every taper straight draws exactly as before tapers."""
    assert json.loads(json.dumps(straight_dump())) == recorded_dump()


def test_tapered_stay_outline_has_kink():
    """FR-18: each edge of a 16 -> 12.5 over 300 seat stay is two segments meeting 300 mm
    (true length) from the tube end (a plate dropout: the node), half-widths 6.25 and 8.0."""
    values = dict(straight_defaults(), rear_dropout="plate", seat_stay_taper_od=12.5,
                  seat_stay_taper_length=300.0)
    frame = solve(values)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    lines = [i for i in _group(side, "OutlineSeatStay") if isinstance(i, Line)]
    assert len(lines) == 4
    stay = next(t for t in frame.tubes if t.name == "seat_stay_l")
    end, far = frame.nodes[stay.end], frame.nodes[stay.start]
    run = math.hypot(far[0] - end[0], far[2] - end[2])
    ux, uz = (far[0] - end[0]) / run, (far[2] - end[2]) / run
    shrink = run / math.dist(end, far)  # the stay splays out of the side plane: foreshortened

    def at(p):
        """(distance along the stay from its dropout end, offset from its center line)."""
        dx, dz = p[0] - end[0], p[1] - end[2]
        return dx * ux + dz * uz, -dx * uz + dz * ux

    for sign in (1, -1):
        mine = [ln for ln in lines if sign * at(ln.a)[1] > 0]
        assert len(mine) == 2
        points = sorted((at(p) for ln in mine for p in (ln.a, ln.b)))
        assert len(points) == 4 and points[1] == pytest.approx(points[2])  # they meet
        (d0, h0), (dk, hk) = points[0], points[1]
        assert d0 == pytest.approx(0.0, abs=1e-6) and abs(h0) == pytest.approx(6.25)
        assert dk == pytest.approx(300.0 * shrink, abs=1e-6) and abs(hk) == pytest.approx(8.0)


# --- degenerate tapers (every tube a drawing draws) ----------------------------------------

def _outline_lines(views):
    return [i for view in views for g in view.items if g.tag.startswith("Outline")
            for i in g.items if isinstance(i, Line)]


def _physical(values, name):
    from sabcad import tapers
    frame = solve(values)
    tube = next(t for t in frame.tubes if t.name == name)
    return tapers.physical_length(frame, tube)


def test_degenerate_taper():
    """Review Focus 1: a taper as long as the tube, or a taper_od equal to od with a length,
    draws with no zero-length line in any outline, in the side view or the true
    views."""
    base = straight_defaults()
    cases = [
        # taper length = the physical length of the tube
        dict(seat_stay_taper_od=12.5, seat_stay_taper_length=_physical(base, "seat_stay_l")),
        dict(chainstay_taper_od=12.5, chainstay_taper_end="bb",
             chainstay_taper_length=_physical(base, "chainstay_l")),
        dict(fork_blade_taper_od=18.0, fork_blade_taper_length=_physical(base, "fork_blade_l")),
        dict(seat_stay_taper_end="top", seat_stay_taper_od=12.5,
             seat_stay_taper_length=_physical(base, "seat_stay_l")),
        # the diameter at the end equals od, with a length
        dict(seat_stay_taper_od=base["seat_stay_od"], seat_stay_taper_length=100.0),
        dict(chainstay_taper_od=base["chainstay_od"], chainstay_taper_length=100.0),
        dict(head_tube_taper_od=base["head_tube_od"], head_tube_taper_length=50.0),
        # a taper that ends exactly at the tang or on a plate's node
        dict(rear_dropout="plate", seat_stay_taper_od=12.5, seat_stay_taper_length=100.0),
    ]
    for changes in cases:
        views = _views(changes)
        lines = _outline_lines(views)
        assert lines, changes
        assert all(math.dist(ln.a, ln.b) > 1e-6 for ln in lines), changes


# --- a flared stay in the dropout view ------------------------------------------------------

FLARED = dict(seat_stay_taper_od=26.0, seat_stay_taper_length=45.0,
              chainstay_taper_od=24.0, chainstay_taper_length=45.0)


def _inside(p, polygon):
    """Ray casting: p is inside the (possibly concave) polygon."""
    x, y = p
    hit = False
    for (x0, y0), (x1, y1) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def test_flared_band_is_concave_and_split_convex():
    """FR-19: a flared stay's band is a hexagon with a reflex corner, which the convex
    clipping cannot use whole; band_pieces gives two convex quadrilaterals whose union is
    the band."""
    from sabcad.dropouts import band_pieces, tube_band
    frame = solve(dict(straight_defaults(), **FLARED))
    band = tube_band(frame, "seat_stay_r", start="tang")
    assert len(band) == 6

    def turns(poly):
        return [(b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                for a, b, c in zip(poly, poly[1:] + poly[:1], poly[2:] + poly[:2])]

    assert any(t < 0 for t in turns(band))  # concave: the premise of the split
    pieces = band_pieces(band)
    assert len(pieces) == 2
    assert all(t > 0 for piece in pieces for t in turns(piece))
    xs, ys = [p[0] for p in band], [p[1] for p in band]
    for k in range(400):  # the union of the pieces is the band
        p = (min(xs) + (max(xs) - min(xs)) * ((k * 37) % 101 + 0.5) / 101,
             min(ys) + (max(ys) - min(ys)) * ((k * 53) % 103 + 0.5) / 103)
        in_pieces = any(_inside(p, piece) for piece in pieces)
        assert in_pieces == _inside(p, band), p


def _near(p, segments):
    from sabcad.convex import point_segment_distance
    return min(point_segment_distance(p, a, b) for a, b in segments)


@pytest.mark.parametrize("style", ["vertical", "track", "vertical_hanger"])
def test_flared_stay_hides_the_dropout_outline_exactly(style):
    """FR-19: with flared stays, the drive-side plate's outline is hidden exactly under the
    stays' bands: a segment of the core's outline with its midpoint outside both bands is
    drawn, one with both ends and its midpoint inside a band is not (point in polygon,
    the concave band taken whole)."""
    from sabcad import dropouts
    from sabcad.dropouts import tube_band
    changes = FLARED | {"rear_dropout": style}
    v = dict(straight_defaults(), **changes)
    frame = solve(v)
    bands = [tube_band(frame, f"{n}_r", start="tang") for n in ("chainstay", "seat_stay")]
    assert all(len(b) == 6 for b in bands)  # flared, ending along the stay
    drawn = [(i.a, i.b) for i in _group(_views(changes)[1], "OutlineDropoutSide")
             if isinstance(i, Line)]
    shape = dropouts.dropout_shape("rear", style, "r", frame, old=v["rear_old"],
                                   thickness=v["dropout_thickness"])
    facets = dropouts.drawing_facets(max(d.r for h in shape.pieces + shape.cutouts for d in h))
    pieces, cutouts = dropouts.shape_polygons(shape, facets)
    core = dropouts.outline_segments(pieces, cutouts[:1])  # the eye hole is a circle

    def mid(seg):
        return ((seg[0][0] + seg[1][0]) / 2, (seg[0][1] + seg[1][1]) / 2)

    def under(p):
        return any(_inside(p, band) for band in bands)

    shown = [s for s in core if not under(mid(s))]
    hidden = [s for s in core if all(under(p) for p in (*s, mid(s)))]
    assert shown and hidden  # the stays do cover part of the plate: not vacuous
    assert all(_near(mid(s), drawn) <= 0.005 for s in shown)
    assert all(_near(mid(s), drawn) > 0.005 for s in hidden)


def test_flared_notch_is_not_hidden():
    """FR-19: the triangle a flared band's reflex corner cuts off its hull is outside the
    band, so hidden_by with the band's convex pieces leaves a segment in it, and hides one
    inside the band."""
    from sabcad.dropouts import band_pieces, hidden_by, tube_band
    band = tube_band(solve(dict(straight_defaults(), **FLARED)), "seat_stay_r", start="tang")
    notch = tuple(sum(band[k][i] for k in (0, 1, 2)) / 3 for i in (0, 1))
    assert not _inside(notch, band)
    probe = [((notch[0] - 0.01, notch[1]), (notch[0] + 0.01, notch[1]))]
    covers = band_pieces(band)
    assert hidden_by(probe, covers) == probe
    inner = tuple(sum(band[k][i] for k in (0, 1, 4, 5)) / 4 for i in (0, 1))
    assert hidden_by([((inner[0] - 0.01, inner[1]), (inner[0] + 0.01, inner[1]))], covers) == []


def test_band_pieces_hide_a_segment_on_their_seam():
    """FR-19: the two convex pieces overlap slightly across their shared chord, so a plate
    segment lying exactly on the chord, inside the band, is hidden (clipping treats a
    segment along one polygon's edge as outside it)."""
    from sabcad.dropouts import band_pieces, hidden_by, tube_band
    for values in (FLARED, dict(seat_stay_taper_od=12.5, seat_stay_taper_length=100.0)):
        band = tube_band(solve(dict(straight_defaults(), **values)), "seat_stay_r", start="tang")
        covers = band_pieces(band)
        r1, l1 = band[1], band[4]  # the chord across the tube where the taper ends
        along = [(r1, l1), (r1, tuple((p + q) / 2 for p, q in zip(r1, l1))),
                 (tuple((3 * p + q) / 4 for p, q in zip(r1, l1)),
                  tuple((p + 3 * q) / 4 for p, q in zip(r1, l1)))]
        for seg in along:
            assert hidden_by([seg], covers) == [], values


def test_flared_slot_clearance_uses_the_whole_band(monkeypatch):
    """FR-5 F2: a slot inside a flared stay's band, along the neck beyond the taper, has
    clearance 0 from the band. Measured against the concave band as if it were convex, a
    segment in the neck not touching its edges was a positive distance away."""
    from sabcad import validate
    from sabcad.dropouts import tang_circle, tube_band
    from sabcad.convex import point_segment_distance
    v = dict(straight_defaults(), **FLARED)
    frame = solve(v)
    band = tube_band(frame, "seat_stay_l", start="tang")
    assert len(band) == 6
    r1, r2, l2, l1 = band[1], band[2], band[3], band[4]
    mid = tuple((p + q) / 2 for p, q in zip(r1, r2))  # the middle of the neck's right edge
    inward = tuple((q - p) for p, q in zip(r1, l1))
    k = 0.3 / math.hypot(*inward)
    a = tuple(m + k * d for m, d in zip(mid, inward))  # 0.3 mm inside the edge
    along = tuple((q - p) / math.dist(r1, r2) for p, q in zip(r1, r2))
    probe = (a, tuple(x + 0.5 * d for x, d in zip(a, along)))
    monkeypatch.setattr(validate, "slot_segment", lambda *args, **kw: probe)
    disc = tang_circle(frame, "seat_stay_l", old=v["rear_old"],
                       thickness=v["dropout_thickness"])
    expected = min(point_segment_distance(disc.center, *probe) - disc.r, 0.0)
    assert expected < 0.3  # the disc is not what the test measures
    assert validate.slot_clearance(v, frame, "seat_stay") == pytest.approx(expected, abs=1e-9)


def test_straight_and_narrowing_slot_clearance_unchanged(monkeypatch):
    """A straight stay's band and a narrowing taper's (4 and 6 points, convex) give the same
    slot clearance as the whole-band call."""
    from sabcad import validate
    from sabcad.convex import point_segment_distance, segment_polygon_distance
    from sabcad.dropouts import tang_circle, tube_band
    for changes in ({}, dict(seat_stay_taper_od=12.5, seat_stay_taper_length=100.0)):
        v = dict(straight_defaults(), **changes)
        frame = solve(v)
        band = tube_band(frame, "seat_stay_l", start="tang")
        a, b = validate.slot_segment("rear", v["rear_dropout"], frame)
        disc = tang_circle(frame, "seat_stay_l", old=v["rear_old"],
                           thickness=v["dropout_thickness"])
        old = min(point_segment_distance(disc.center, a, b) - disc.r,
                  segment_polygon_distance(a, b, band))
        assert validate.slot_clearance(v, frame, "seat_stay") == pytest.approx(old, abs=1e-9)


# --- the pages ------------------------------------------------------------------------------

TAPERED = dict(seat_stay_taper_od=12.5, seat_stay_taper_length=300.0,
               chainstay_taper_od=20.0, chainstay_taper_length=250.0,
               fork_blade_taper_od=14.0, fork_blade_taper_length=250.0,
               head_tube_taper_od=44.0, head_tube_taper_length=60.0)


@pytest.mark.parametrize("name, changes", [
    ("tapered stays and blades", {}),
    ("plate dropouts", {"rear_dropout": "plate"}),
    ("hellenic", {"layout": "hellenic"}),
    ("taper at the top of the stay", {"seat_stay_taper_end": "top"})])
def test_pages_render_with_tapers(name, changes):
    """FR-17 to FR-21: make_pdf with tapered stays, blades and a flared head tube renders
    four pages, and on pages 2 and 3 no label overlaps another label or any drawn line,
    nor does a dimension line pass through a label (the page tests' clearance helpers)."""
    import pdf_tools
    from sabcad.drawing.sheet import make_pdf
    from test_side_page import check_breaks, label_quads

    values = dict(straight_defaults(), **{**TAPERED, **changes})
    frame = solve(values)
    data = make_pdf(frame, values, "2026-12-04")
    streams = pdf_tools.content_streams(data)
    assert len(streams) == 4
    for stream in streams[1:3]:
        words = label_quads(stream)
        for i, (wa, a) in enumerate(words):
            for wb, b in words[i + 1:]:
                assert not pdf_tools.overlap(a, b), (name, wa, wb)
        for word, box in words:
            for tags, _, closed, pts in pdf_tools.stroked_paths(stream):
                for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                    assert not pdf_tools.overlap(box, list(seg)), (name, word, tags)
        assert check_breaks(stream) > 20

