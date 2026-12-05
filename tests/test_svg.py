# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""SVG renderer for drawing views (FR-28: live drawings come from the same View items)."""

import math
import re
import xml.etree.ElementTree as ET
from collections import Counter

import pdf_tools
import pytest
from test_rear_page import DROPOUT_CASES, STAY_TOP_CASES, views_of
from test_side_page import CASES as SIDE_CASES

from sabcad.drawing.primitives import (
    Arc,
    Circle,
    Line,
    Marked,
    Polyline,
    Text,
    View,
    arc_points,
    text_start,
    text_width,
)
from sabcad.drawing.compose import tab_views
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views, view_svg
from straight import straight_defaults
from sabcad.pdf.writer import DASHES_MM, WIDTHS_MM
from sabcad.solve import solve
from sabcad.validate import check

NS = "{http://www.w3.org/2000/svg}"


def root(view: View, **kw) -> ET.Element:
    return ET.fromstring(view_svg(view, **kw))


def find(el: ET.Element, tag: str) -> list[ET.Element]:
    return list(el.iter(NS + tag))


def box(name: str = "b") -> View:
    return View(name, [Polyline(((0, 0), (100, 0), (100, 50), (0, 50)), "outline", True)])


def test_line_coordinates_and_style():
    """FR-28: a line is drawn at its View coordinates with the FR-21 outline width."""
    (ln,) = find(root(View("v", [Line((0, 0), (100, 50), "outline")])), "line")
    assert (ln.get("x1"), ln.get("y1"), ln.get("x2"), ln.get("y2")) == ("0", "0", "100", "50")
    assert ln.get("stroke-width") == "0.35"
    assert ln.get("stroke-dasharray") is None


def test_center_dash():
    """FR-28/FR-21: center lines use the PDF's dash-dot pattern."""
    (ln,) = find(root(View("v", [Line((0, 0), (10, 0), "center")])), "line")
    assert ln.get("stroke-dasharray") == "6 1.5 0.5 1.5"
    assert ln.get("stroke-width") == "0.25"


def test_dim_width():
    """FR-28/FR-21: dimension lines are 0.18 mm."""
    (ln,) = find(root(View("v", [Line((0, 0), (10, 0), "dim")])), "line")
    assert ln.get("stroke-width") == "0.18"


def test_circle_arc_polyline():
    """FR-28: circles, arcs (as the PDF's arc points) and closed polylines."""
    arc = Arc((5, 5), 20, 10, 80, "outline")
    r = root(View("v", [Circle((1, 2), 7.5, "outline"), arc, box().items[0]]))
    (c,) = find(r, "circle")
    assert (c.get("cx"), c.get("cy"), c.get("r")) == ("1", "2", "7.5")
    (pl,) = find(r, "polyline")
    got = [tuple(map(float, p.split(","))) for p in pl.get("points").split()]
    want = arc_points(arc.center, arc.r, arc.start_deg, arc.end_deg)
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert abs(g[0] - w[0]) < 1e-4 and abs(g[1] - w[1]) < 1e-4
    (pg,) = find(r, "polygon")
    assert pg.get("points") == "0,0 100,0 100,50 0,50"


def test_text_position_and_anchor():
    """FR-28: text is escaped, at its point with y re-flipped, sized, anchored."""
    items = [
        Text((10, 20), "a<b & c", 4.0, "start"),
        Text((1, 2), "m", 3.5, "middle"),
        Text((3, 4), "e", 3.5, "end"),
    ]
    ts = find(root(View("v", items)), "text")
    assert [t.text for t in ts] == ["a<b & c", "m", "e"]
    assert [t.get("text-anchor") for t in ts] == ["start", "middle", "end"]
    assert ts[0].get("font-size") == "4"
    assert (ts[0].get("x"), ts[0].get("y")) == ("10", "-20")
    assert ts[0].get("transform") == "scale(1,-1)"
    assert "a&lt;b &amp; c" in view_svg(View("v", items))


def _matrix(transform: str):
    """The 2x3 matrix (a, b, c, d, e, f) of an SVG transform list of scale and rotate."""
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

    def mul(p, q):
        a, b, c, d, e, f = p
        A, B, C, D, E, F = q
        return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D,
                a * E + c * F + e, b * E + d * F + f)

    for name, args in re.findall(r"(\w+)\(([^)]*)\)", transform):
        v = [float(x) for x in re.split(r"[\s,]+", args.strip())]
        if name == "scale":
            m = mul(m, (v[0], 0, 0, v[1], 0, 0))
        elif name == "rotate":
            t = math.radians(v[0])
            cx, cy = (v[1], v[2]) if len(v) == 3 else (0, 0)
            m = mul(m, (1, 0, 0, 1, cx, cy))
            m = mul(m, (math.cos(t), math.sin(t), -math.sin(t), math.cos(t), 0, 0))
            m = mul(m, (1, 0, 0, 1, -cx, -cy))
        else:
            raise AssertionError(name)
    return m


def _apply(m, x, y, vector=False):
    a, b, c, d, e, f = m
    return (a * x + c * y + (0 if vector else e), b * x + d * y + (0 if vector else f))


@pytest.mark.parametrize("angle", [30.0, -73.0, 90.0])
def test_rotated_text_upright_about_anchor(angle):
    """FR-28, FR-18: turned text is drawn about its anchor and reads upright. The text's own
    transform takes its (x, y) to its anchor in the View (inside the drawing's one y flip),
    its baseline runs at `angle` from +x and its glyphs rise along the baseline's left
    normal (y up in the View)."""
    item = Text((10, 20), "540.0mm", 3.5, "middle", angle_deg=angle)
    svg = root(View("v", [item]))
    (_,) = [g for g in find(svg, "g") if g.get("transform") == "scale(1,-1)"]  # the flip
    (t,) = find(svg, "text")
    to_view = _matrix(t.get("transform"))  # text space -> View (y up)
    x, y = float(t.get("x")), float(t.get("y"))
    assert _apply(to_view, x, y) == pytest.approx((10, 20), abs=1e-4)
    r = math.radians(angle)
    assert _apply(to_view, 1, 0, vector=True) == pytest.approx((math.cos(r), math.sin(r)),
                                                               abs=1e-4)
    # SVG glyphs rise towards -y of the text's own space.
    assert _apply(to_view, 0, -1, vector=True) == pytest.approx((-math.sin(r), math.cos(r)),
                                                                abs=1e-4)


def test_default_margin():
    """FR-28: view_svg's own default margin is 10 mm; the page's 25 mm comes from the bridge
    (test_bridge.test_screen_margin)."""
    assert root(box()).get("viewBox") == "-10 -60 120 70"


def test_marked_group():
    """FR-28: a Marked group becomes <g data-tag> around its items."""
    r = root(View("v", [Marked("DimStack", [Line((0, 0), (1, 1), "dim")])]))
    (g,) = [g for g in find(r, "g") if g.get("data-tag") == "DimStack"]
    assert len(find(g, "line")) == 1


def test_viewbox():
    """FR-28: viewBox is the bbox plus margin on every side, in mm."""
    r = root(box(), margin=10)
    # y is flipped once by the group, so the top edge is -(ymax + margin).
    assert r.get("viewBox") == "-10 -60 120 70"


def test_combine_views():
    """FR-28: views sit side by side with a gap, bottoms at y = 0."""
    a = View("one", box().items)
    b = View("two", [Polyline(((500, 70), (600, 70), (600, 120), (500, 120)), "outline", True)])
    c = combine_views([a, b], gap=30)
    assert c.name == "combined"
    assert c.bbox() == (0, 0, 230, 50)
    tags = [i.tag for i in c.items]
    assert tags == ["one", "two"]
    assert c.items[1].items[0].points[0] == (130, 0)


def _flat(items):
    for i in items:
        if isinstance(i, Marked):
            yield from _flat(i.items)
        else:
            yield i


def _sty(style):
    return (_r(WIDTHS_MM[style]), tuple(_r(d) for d in DASHES_MM[style]))


def _sty_el(el):
    dash = el.get("stroke-dasharray")
    return (
        _r(el.get("stroke-width")),
        tuple(_r(d) for d in dash.split()) if dash else (),
    )


def _r(v):
    return round(round(float(v), 4), 2) + 0.0


def test_side_view_matches_pdf_items():
    """FR-28: every line, circle and text of the PDF drawing is on screen, text at its
    angle."""
    frame, _ = check(straight_defaults())
    view = side_view(frame, bb_shell_od=38)
    want = Counter()
    for i in _flat(view.items):
        if isinstance(i, Line):
            want[("line", _r(i.a[0]), _r(i.a[1]), _r(i.b[0]), _r(i.b[1]), _sty(i.style))] += 1
        elif isinstance(i, Circle):
            want[("circle", _r(i.center[0]), _r(i.center[1]), _r(i.r), _sty(i.style))] += 1
        elif isinstance(i, Text):
            want[("text", _r(i.at[0]), _r(i.at[1]), i.text, _r(i.size), _r(i.angle_deg))] += 1
        elif isinstance(i, Arc):
            pts = arc_points(i.center, i.r, i.start_deg, i.end_deg)
            want[("polyline", tuple((_r(x), _r(y)) for x, y in pts), _sty(i.style))] += 1
        elif isinstance(i, Polyline):
            kind = "polygon" if i.closed else "polyline"
            want[(kind, tuple((_r(x), _r(y)) for x, y in i.points), _sty(i.style))] += 1
    got = Counter()
    for el in root(view).iter():
        t = el.tag.removeprefix(NS)
        if t == "line":
            got[("line", *(_r(el.get(k)) for k in ("x1", "y1", "x2", "y2")), _sty_el(el))] += 1
        elif t == "circle":
            got[("circle", *(_r(el.get(k)) for k in ("cx", "cy", "r")), _sty_el(el))] += 1
        elif t == "text":
            turn = re.search(r"rotate\(([-\d.]+)", el.get("transform"))
            got[("text", _r(el.get("x")), _r(-float(el.get("y"))), el.text,
                 _r(el.get("font-size")), _r(-float(turn[1])) if turn else 0.0)] += 1
        elif t in ("polyline", "polygon"):
            pts = tuple(
                tuple(_r(v) for v in p.split(",")) for p in el.get("points").split()
            )
            got[(t, pts, _sty_el(el))] += 1
    assert got == want
    assert sum(want.values()) > 50
    assert re.match(r"<svg ", view_svg(view))


def test_empty_view_raises():
    """FR-28: an empty view is an error, not a zero-size drawing."""
    with pytest.raises(ValueError, match="view empty has no items"):
        view_svg(View("empty", []))
    with pytest.raises(ValueError, match="view empty has no items"):
        combine_views([box(), View("empty", [])])
    with pytest.raises(ValueError, match="no views to combine"):
        combine_views([])


def test_label_strings_on_screen():
    """FR-18 label text, FR-28: each tab's SVG carries exactly its views' PDF labels, as FR-18
    words them, with HW-1's values (the lists in test_side_page and test_along, and the true
    views' by hand), the dropout view's stay angle (FR-19) among them."""
    from data.reference_frames import HW1
    from sabcad.drawing.compose import tab_views
    from sabcad.solve import solve
    from test_along import ALONG_LABELS_HW1
    from test_rear_page import _hand_angle, _hand_stays, _theta
    from test_side_page import SIDE_LABELS_HW1

    v = dict(HW1["values"], design_name="HW-1")
    frame = solve(v)
    tabs = {tab: sorted(t.text for t in find(root(view), "text"))
            for tab, view in tab_views(frame, v).items()}
    cs, ss = _hand_stays(HW1)
    assert tabs["side"] == sorted([*SIDE_LABELS_HW1.values(), *ALONG_LABELS_HW1["seat_stay"]])
    # FR-5a: HW-1's seat stays are capped square (the defaults), their ends clear of the seat
    # tube, so the length to tip, "TIP <value>mm", is the stay's length; the cap angle reads
    # 0.0°.
    assert tabs["seatstays"] == sorted([
        f"{HW1['seat_stay_length_3d']:.1f}mm", f"{_hand_angle(ss):.1f}°",
        f"TIP {HW1['seat_stay_length_3d']:.1f}mm", "0.0°"])
    assert tabs["chainstays"] == sorted([
        *ALONG_LABELS_HW1["chainstay"], f"{HW1['chainstay_length_3d']:.1f}mm",
        f"{_hand_angle(cs):.1f}°", f"{_theta(v):.1f}°"])  # FR-19: the dropout view's stay angle


def _svg_dim_lines_and_labels(svg: ET.Element):
    """From an SVG: (group, segments) of every dimension-style element (0.18 mm wide:
    lines, polylines such as arcs, circles) and (group, text, box grown by 1 mm) of every
    label; a group is the innermost data-tag around the element."""
    lines, labels = [], []

    def walk(el, group):
        tag = el.tag.removeprefix(NS)
        if tag == "g":
            group = el.get("data-tag", group)
        elif el.get("stroke-width") == "0.18":
            if tag == "line":
                pts = [(float(el.get("x1")), float(el.get("y1"))),
                       (float(el.get("x2")), float(el.get("y2")))]
            elif tag == "circle":
                pts = arc_points((float(el.get("cx")), float(el.get("cy"))),
                                 float(el.get("r")), 0, 360)
            else:
                pts = [tuple(float(v) for v in p.split(",")) for p in el.get("points").split()]
            lines.append((group, list(zip(pts, pts[1:]))))
        elif tag == "text":
            turn = re.search(r"rotate\(([-\d.]+)", el.get("transform"))
            t = Text((float(el.get("x")), -float(el.get("y"))), el.text,
                     float(el.get("font-size")), el.get("text-anchor"),
                     -float(turn[1]) if turn else 0.0)
            labels.append((group, t.text, pdf_tools.run_quad(
                text_start(t), t.angle_deg, text_width(t.text, t.size), t.size, -1.0)))
        for child in el:
            walk(child, group)

    walk(svg, None)
    return lines, labels


@pytest.mark.parametrize("name", list(SIDE_CASES | STAY_TOP_CASES | DROPOUT_CASES))
def test_dim_lines_break_behind_labels_on_screen(name):
    """FR-18, FR-28: in each tab's SVG, as on the PDF pages, no dimension or
    extension line passes behind another dimension's label: each is broken there, leaving
    at least 1 mm clear around the label's box (at the label's true size). Also for page 3's
    seat stay top cases (FR-5a), on both layouts, and for each rear dropout style's view
    (FR-19) and the narrow stay angle."""
    v = (SIDE_CASES | STAY_TOP_CASES | DROPOUT_CASES)[name]
    frame = solve(v)
    views = tab_views(frame, v)
    for which, view in views.items():
        lines, labels = _svg_dim_lines_and_labels(root(view))
        assert len(lines) > (10 if which == "seatstays" else 20), which
        assert len(labels) > (2 if which == "seatstays" else 5), which
        for group, segs in lines:
            for label_group, text, quad in labels:
                if label_group != group:
                    for seg in segs:
                        assert not pdf_tools.overlap(quad, list(seg)), (which, text, group)


def _items_counter(items):
    """What each item draws, as a Counter (as test_side_view_matches_pdf_items reads it)."""
    out = Counter()
    for i in _flat(items):
        if isinstance(i, Line):
            out[("line", _r(i.a[0]), _r(i.a[1]), _r(i.b[0]), _r(i.b[1]), _sty(i.style))] += 1
        elif isinstance(i, Circle):
            out[("circle", _r(i.center[0]), _r(i.center[1]), _r(i.r), _sty(i.style))] += 1
        elif isinstance(i, Text):
            out[("text", _r(i.at[0]), _r(i.at[1]), i.text, _r(i.size), _r(i.angle_deg))] += 1
        elif isinstance(i, Arc):
            pts = arc_points(i.center, i.r, i.start_deg, i.end_deg)
            out[("polyline", tuple((_r(x), _r(y)) for x, y in pts), _sty(i.style))] += 1
    return out


def _svg_counter(group):
    out = Counter()
    for el in group.iter():
        t = el.tag.removeprefix(NS)
        if t == "line":
            out[("line", *(_r(el.get(k)) for k in ("x1", "y1", "x2", "y2")), _sty_el(el))] += 1
        elif t == "circle":
            out[("circle", *(_r(el.get(k)) for k in ("cx", "cy", "r")), _sty_el(el))] += 1
        elif t == "text":
            turn = re.search(r"rotate\(([-\d.]+)", el.get("transform"))
            out[("text", _r(el.get("x")), _r(-float(el.get("y"))), el.text,
                 _r(el.get("font-size")), _r(-float(turn[1])) if turn else 0.0)] += 1
        elif t == "polyline":
            pts = tuple(tuple(_r(v) for v in p.split(",")) for p in el.get("points").split())
            out[("polyline", pts, _sty_el(el))] += 1
    return out


@pytest.mark.parametrize("name", list(DROPOUT_CASES))
def test_dropout_view_svg_items_equal_pdf_items(name):
    """FR-19, FR-28: the dropout view in the Rear SVG is the PDF's view, item for item:
    every line, circle, arc and text of its seven groups is on screen, in the first group
    (`dropoutside`); and page 3 draws as many paths in each group as the screen does."""
    from test_rear_page import DROPOUT_TAGS, _render
    v = DROPOUT_CASES[name]
    frame = solve(v)
    views = views_of(frame, v)
    combined = combine_views(views)
    svg = root(combined)
    groups = [g for g in svg.iter(NS + "g") if g.get("data-tag")]
    assert groups[0].get("data-tag") == "dropoutside"
    first = combined.items[0]
    assert _svg_counter(groups[0]) == _items_counter(first.items)
    assert sum(_items_counter(first.items).values()) > 10
    _, _, stream = _render(v, "svg-pdf-" + name)
    paths = pdf_tools.stroked_paths(stream)
    for tag in DROPOUT_TAGS:
        on_page = [p for p in paths if p[0][-1:] == (tag,)]
        els = [g for g in groups[0].iter(NS + "g") if g.get("data-tag") == tag]
        [el] = els
        on_screen = [e for e in el.iter() if e.tag.removeprefix(NS) in ("line", "polyline", "circle")]
        assert len(on_page) == len(on_screen) > 0, tag  # one path per line, arc or circle
