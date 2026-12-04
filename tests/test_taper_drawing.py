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

from sabcad.drawing.primitives import Line
from sabcad.drawing.rear import rear_views
from sabcad.drawing.side import side_view
from sabcad.params import defaults
from sabcad.solve import solve

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "straight_views.json"

# Straight designs: the defaults, a Hellenic layout, a track dropout, a plate dropout.
STRAIGHT = {"diamond": {}, "hellenic": {"layout": "hellenic"},
            "track": {"rear_dropout": "track"}, "plate": {"rear_dropout": "plate"}}


def _rear(frame, v):
    return rear_views(frame, rear_old=v["rear_old"], dropout_thickness=v["dropout_thickness"],
                      bb_shell_od=v["bb_shell_od"], bb_shell_width=v["bb_shell_width"],
                      ss_top_style=v["ss_top_style"], ss_cap_angle=v["ss_cap_angle"],
                      rear_dropout=v["rear_dropout"])


def _views(values):
    v = dict(defaults(), **values)
    frame = solve(v)
    return [side_view(frame, bb_shell_od=v["bb_shell_od"]), *_rear(frame, v)]


def straight_dump() -> dict:
    """Every view's items of the straight designs, as JSON-ready data."""
    return {name: [dataclasses.asdict(view) for view in _views(changes)]
            for name, changes in STRAIGHT.items()}


def _group(view, tag):
    [group] = [i for i in view.items if i.tag == tag]
    return group.items


def test_straight_outline_unchanged():
    """FR-18, FR-19: a design with every taper straight draws exactly as before tapers."""
    expected = json.loads(FIXTURE.read_text())
    assert json.loads(json.dumps(straight_dump())) == expected


def test_tapered_stay_outline_has_kink():
    """FR-18: each edge of a 16 -> 12.5 over 300 seat stay is two segments meeting 300 mm
    (true length) from the tube end (a plate dropout: the node), half-widths 6.25 and 8.0."""
    values = dict(defaults(), rear_dropout="plate", seat_stay_taper_od=12.5,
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
        """(distance along the stay from its dropout end, offset from its centre line)."""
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
    draws with no zero-length line in any outline, in the side view, the plan or the true
    views."""
    base = defaults()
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
    frame = solve(dict(defaults(), **FLARED))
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
    v = dict(defaults(), **changes)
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
    band = tube_band(solve(dict(defaults(), **FLARED)), "seat_stay_r", start="tang")
    notch = tuple(sum(band[k][i] for k in (0, 1, 2)) / 3 for i in (0, 1))
    assert not _inside(notch, band)
    probe = [((notch[0] - 0.01, notch[1]), (notch[0] + 0.01, notch[1]))]
    covers = band_pieces(band)
    assert hidden_by(probe, covers) == probe
    inner = tuple(sum(band[k][i] for k in (0, 1, 4, 5)) / 4 for i in (0, 1))
    assert hidden_by([((inner[0] - 0.01, inner[1]), (inner[0] + 0.01, inner[1]))], covers) == []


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
    three pages, and on pages 2 and 3 no label overlaps another label or any drawn line,
    nor does a dimension line pass through a label (the page tests' clearance helpers)."""
    import pdf_tools
    from sabcad.drawing.sheet import make_pdf
    from test_side_page import check_breaks, label_quads

    values = dict(defaults(), **{**TAPERED, **changes})
    frame = solve(values)
    data = make_pdf(frame, values, "2026-12-04")
    streams = pdf_tools.content_streams(data)
    assert len(streams) == 3
    for stream in streams[1:]:
        words = label_quads(stream)
        for i, (wa, a) in enumerate(words):
            for wb, b in words[i + 1:]:
                assert not pdf_tools.overlap(a, b), (name, wa, wb)
        for word, box in words:
            for tags, _, closed, pts in pdf_tools.stroked_paths(stream):
                for seg in zip(pts, pts[1:] + (pts[:1] if closed else [])):
                    assert not pdf_tools.overlap(box, list(seg)), (name, word, tags)
        assert check_breaks(stream) > 20
