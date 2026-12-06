# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Stays and blades end at their dropouts in every drawing, and the Side view draws the
dropouts (PRD FR-11, FR-18, FR-19, FR-19a).

A stay's or blade's outline ends square at its tang, `dropouts.tube_end`: the dropout node plus
the tang distance (35 mm for a chainstay, 30 mm for a seat stay or fork blade, FR-11) along its
end leg, with a closing line across it as wide as the tube there; at the node itself for the
`plate` style. A wrap-around seat stay, drawn whole from one dropout to the other, ends at both
tangs. The center lines still run node to node. The expected ends are worked here from the frame's
nodes and each view's own definition (the side plane, the stay pair's plane of FR-19a, the true
length of FR-19), never read back from the drawing code.
"""

import math
import re
from pathlib import Path

import pdf_tools
import pytest
from straight import straight_defaults

from sabcad.curves import leg_direction
from sabcad.drawing import compose, sheet
from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.primitives import Circle, Line, Marked, Polyline, View
from sabcad.drawing.side import side_view
from sabcad.dropouts import PLATE_HEIGHT, PLATE_LENGTH, tube_end
from sabcad.params import defaults
from sabcad.tapers import od_at_node
from sabcad.validate import check
from sabcad.wrap import tube_wrap

ROOT = Path(__file__).resolve().parent.parent
TANG = {"chainstay": 35.0, "seat_stay": 30.0, "fork_blade": 30.0}  # FR-11, mm from the node
STRAIGHT_STAYS = {"seat_stay_taper_length": 0.0, "chainstay_taper_length": 0.0}
PLATES = {"rear_dropout": "plate", "front_dropout": "plate"}

DESIGNS = {
    "defaults": defaults(),  # tapered stays and bent stays and blade (candidate B)
    "straight, untapered": dict(straight_defaults(), **STRAIGHT_STAYS),
    "straight, tapered": straight_defaults(),
    "wrap-around": dict(defaults(), ss_top_style="wraparound"),
    "hellenic": dict(defaults(), layout="hellenic"),
    "plate, bent": dict(defaults(), **PLATES),
    "plate, straight": dict(straight_defaults(), **STRAIGHT_STAYS, **PLATES),
    "plate, wrap-around": dict(defaults(), ss_top_style="wraparound", **PLATES),
    "vertical rear": dict(defaults(), rear_dropout="vertical"),
    "track rear": dict(defaults(), rear_dropout="track"),
}
_BUILT: dict = {}


def built(name):
    """(values, frame, page 2's view, page 3's views by name), once per design."""
    if name not in _BUILT:
        values = DESIGNS[name]
        frame, problems = check(values)
        assert problems == [], name
        page3 = {v.name: v for v in compose.page3_views(frame, values)}
        _BUILT[name] = (values, frame, compose.page2_view(frame, values), page3)
    return _BUILT[name]


# --- reading a view --------------------------------------------------------------------


def group(items, tag):
    """The leaf items of the group `tag`, wherever it nests (the along views sit inside page
    2's view); [] when there is none."""
    out = []
    for item in items:
        if isinstance(item, Marked):
            out += item.items if item.tag == tag else group(item.items, tag)
    return out


def lines(items, tag):
    return [i for i in group(items, tag) if isinstance(i, Line)]


def _sub(p, q):
    return (p[0] - q[0], p[1] - q[1])


def _dot(p, q):
    return p[0] * q[0] + p[1] * q[1]


def _unit(p):
    k = math.hypot(*p)
    return (p[0] / k, p[1] / k)


def _at(p, u, k):
    return (p[0] + k * u[0], p[1] + k * u[1])


def tube_of(frame, name):
    return next(t for t in frame.tubes if t.name == name)


def tang_of(values, name):
    """How far the outline of the tube `name` ends from its node in `values`' design: the tang
    distance of FR-11 by hand, 0 for a plate."""
    end = "front" if name.startswith("fork") else "rear"
    return 0.0 if values[f"{end}_dropout"] == "plate" else TANG[name.rsplit("_", 1)[0]]


def center_ends(items, tag):
    """The first and last point of the center line group `tag` (a Line or a Polyline)."""
    [center] = group(items, tag)
    pts = [center.a, center.b] if isinstance(center, Line) else list(center.points)
    return pts[0], pts[-1]


# --- what each view draws: the node, the end and the direction into the stay ----------------


def side_end(values, frame, name):
    """(node, end, u) in the side plane (model x, z): the node, where the outline stops and the
    unit direction of the end leg, projected."""
    t = tube_of(frame, name)
    node3 = frame.nodes[t.end]
    node = (node3[0], node3[2])
    stop = tube_end(frame, name) if tang_of(values, name) else node3
    leg = leg_direction(frame.nodes, t, at_dropout=True)
    return node, (stop[0], stop[2]), _unit((leg[0], leg[2]))


def along_end(values, frame, name, items, tag, pair, end_of_center):
    """(node, end, u) in the stay pair's plane (FR-19a): a model vector w is drawn as
    (w . d) d2 + (-w_y) n; the node is where the stay's center line ends (`end_of_center`)."""
    left = tube_of(frame, f"{pair}_l")
    a3 = frame.nodes[left.end]
    far = tube_wrap(frame.nodes, left).corner if left.wrap_radius else frame.nodes[left.start]
    d2 = _unit((far[0] - a3[0], far[2] - a3[2]))
    up = pair == "seat_stay"
    sign = 1.0 if (d2[0] > 0) == up else -1.0
    n = (-sign * d2[1], sign * d2[0])

    def draw(w):
        along = w[0] * d2[0] + w[2] * d2[1]
        return (along * d2[0] - w[1] * n[0], along * d2[1] - w[1] * n[1])

    t = tube_of(frame, name)
    node = center_ends(items, tag)[end_of_center]
    node3 = frame.nodes[t.end]
    stop = tube_end(frame, name) if tang_of(values, name) else node3
    leg = leg_direction(frame.nodes, t, at_dropout=True)
    w = tuple(s - p for s, p in zip(stop, node3))
    return node, _at(node, draw(w), 1.0), _unit(draw(leg))


def true_end(values, items, tag, name):
    """(node, end, u) in a true-length view: lengths are true, the center line is the stay."""
    [center] = group(items, tag)
    u = _unit(_sub(center.b, center.a))
    return center.a, _at(center.a, u, tang_of(values, name)), u


# --- the checks --------------------------------------------------------------------------------


def check_end(items, tag, node, end, u, od):
    """The outline group `tag` ends square at `end`: one closing line across the stay, `od` long,
    centered on `end`, square to `u`; both edges begin at its ends; nothing is drawn nearer the
    dropout than the closing line."""
    outline = lines(items, tag)
    assert outline, tag
    caps = [ln for ln in outline if math.dist(_at(ln.a, _sub(ln.b, ln.a), 0.5), end) < 1e-6
            and abs(_dot(_sub(ln.b, ln.a), u)) < 1e-6]
    assert len(caps) == 1, (tag, len(caps))
    cap = caps[0]
    assert math.dist(cap.a, cap.b) == pytest.approx(od, abs=1e-6), tag
    for corner in (cap.a, cap.b):
        assert sum(math.dist(corner, p) < 1e-6 for ln in outline for p in (ln.a, ln.b)) == 2, tag
    for ln in outline:
        for p in (ln.a, ln.b):
            assert _dot(_sub(p, end), u) > -1e-6, (tag, p)
    return cap


def removed(outline, end, u, node):
    """How much of `outline`'s length lies on the dropout side of the plane through `end` square
    to `u`, among the lines that start within 100 mm of `node` (a tang and a radius, not the other
    dropout's stay, 140 mm away at the narrowest): what an outline to the node draws
    beyond what one that begins at `end` does."""
    total = 0.0
    for ln in outline:
        if min(math.dist(ln.a, node), math.dist(ln.b, node)) > 100.0:
            continue
        s0, s1 = _dot(_sub(ln.a, end), u), _dot(_sub(ln.b, end), u)
        length = math.dist(ln.a, ln.b)
        if max(s0, s1) <= 1e-9:
            total += length
        elif min(s0, s1) < -1e-9:
            total += length * -min(s0, s1) / abs(s0 - s1)
    return total


def drawn_total(items, tag, caps):
    """The total length of the lines of group `tag`, less the closing lines `caps`."""
    return sum(math.dist(ln.a, ln.b) for ln in lines(items, tag) if ln not in caps)


# --- the Side view -----------------------------------------------------------------------------

SIDE_TUBES = (("OutlineChainstay", "CenterChainstay", "chainstay_l"),
              ("OutlineSeatStay", "CenterSeatStay", "seat_stay_l"),
              ("OutlineForkBlade", "CenterForkBlade", "fork_blade_l"))


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("tag,center,name", SIDE_TUBES)
def test_side_view_stays_end_at_their_tangs(design, tag, center, name):
    """FR-18: in the Side view each stay's and blade's outline ends square at its tang (at the
    node for `plate`), as wide as the tube there, with the closing line across; it draws what
    the outline to the axle drew beyond that line, and the far end is unchanged."""
    values, frame, page2, _ = built(design)
    node, end, u = side_end(values, frame, name)
    t = tube_of(frame, name)
    cap = check_end(page2.items, tag, node, end, u, od_at_node(frame, t, t.end))
    old = side_view(frame, bb_shell_od=values["bb_shell_od"])
    assert drawn_total(page2.items, tag, [cap]) == pytest.approx(
        drawn_total(old.items, tag, []) - removed(lines(old.items, tag), end, u, node), abs=1e-6)


@pytest.mark.parametrize("name", ["chainstay_l", "seat_stay_l", "fork_blade_l"])
def test_the_tang_distances(name):
    """FR-11: the tang is 35 mm along a chainstay, 30 mm along a seat stay or blade, from the
    node, along the end leg; the drawings' ends are that."""
    values, frame, _, _ = built("defaults")
    t = tube_of(frame, name)
    assert math.dist(frame.nodes[t.end], tube_end(frame, name)) == pytest.approx(
        TANG[name.rsplit("_", 1)[0]])


@pytest.mark.parametrize("design", DESIGNS)
def test_the_center_lines_still_run_to_the_nodes(design):
    """FR-18: the center lines are the geometry, node to node, with the style: they end at the
    axle in the Side view, whatever the dropout."""
    values, frame, page2, _ = built(design)
    for center, name in (("CenterChainstay", "chainstay_l"), ("CenterSeatStay", "seat_stay_l"),
                         ("CenterForkBlade", "fork_blade_l")):
        node = frame.nodes[tube_of(frame, name).end]
        assert math.dist(center_ends(page2.items, center)[1], (node[0], node[2])) < 1e-9, name


def test_without_the_design_the_side_view_is_as_before():
    """The interface: `dropouts` gives the groups and the ends; without it the Side view draws
    no dropout and the stays run to the axle."""
    values, frame, _, _ = built("defaults")
    plain = side_view(frame, bb_shell_od=values["bb_shell_od"])
    tags = {i.tag for i in plain.items if isinstance(i, Marked)}
    assert not {"OutlineDropoutRear", "OutlineDropoutFront"} & tags
    full = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
    assert {"OutlineDropoutRear", "OutlineDropoutFront"} <= {
        i.tag for i in full.items if isinstance(i, Marked)}


# --- the dropouts in the Side view -----------------------------------------------------------


def points(items):
    return [p for i in items if isinstance(i, Line) for p in (i.a, i.b)]


def test_the_default_side_view_draws_both_dropouts():
    """FR-18, FR-11: at the defaults (vertical_hanger rear, vertical front) the Side view draws
    the rear and front dropouts: the rear's boss (radius 12), slot (half width 5) and the
    hanger's eye (a circle of radius 5, 25 mm from the axle, 30 degrees forward of straight
    down) about the rear axle; the front's boss (radius 11) and slot (half width 4.5), and no
    eye, about the front axle."""
    values, frame, page2, _ = built("defaults")
    rear, front = (group(page2.items, f"OutlineDropout{e}") for e in ("Rear", "Front"))
    ax, az = frame.nodes["rear_axle"][0], frame.nodes["rear_axle"][2]
    fx, fz = frame.nodes["front_axle"][0], frame.nodes["front_axle"][2]
    assert rear and front
    [eye] = [i for i in rear if isinstance(i, Circle)]
    assert eye.r == pytest.approx(5.0)
    assert eye.center == pytest.approx((ax - 25 * math.sin(math.radians(30)),
                                        az - 25 * math.cos(math.radians(30))))
    assert not [i for i in front if isinstance(i, Circle)]
    for items, (cx, cz), boss, slot in ((rear, (ax, az), 12.0, 5.0),
                                        (front, (fx, fz), 11.0, 4.5)):
        near = [math.dist(p, (cx, cz)) for p in points(items)]
        assert any(abs(d - boss) < 1e-6 for d in near), boss  # the boss's outline
        assert any(abs(d - slot) < 1e-6 for d in near), slot  # the slot's end


@pytest.mark.parametrize("design", ["defaults", "straight, untapered", "wrap-around",
                                    "vertical rear", "track rear", "hellenic"])
def test_the_rear_dropout_is_page_3s(design):
    """FR-18, FR-19: the Side view's rear dropout is page 3's dropout outline, the same lines in
    the same place (before either view is placed): the right plate's, hidden where the stays'
    bands cover it."""
    _, _, page2, page3 = built(design)

    def key(items):
        segs = sorted(tuple(sorted((tuple(round(c, 6) for c in i.a),
                                    tuple(round(c, 6) for c in i.b))))
                      for i in items if isinstance(i, Line))
        holes = sorted((tuple(round(c, 6) for c in i.center), round(i.r, 6))
                       for i in items if isinstance(i, Circle))
        return segs, holes

    mine = group(page2.items, "OutlineDropoutRear")
    theirs = group(page3["dropout_side"].items, "OutlineDropoutSide")
    assert theirs and key(mine) == key(theirs)


def _band(a, b, r0, r1):
    """The rectangle (or trapezoid) of a straight stay from a to b, r0 wide at a, r1 at b, as
    a function: whether a point is strictly inside it."""
    u = _unit(_sub(b, a))
    length = math.dist(a, b)

    def inside(p):
        along = _dot(_sub(p, a), u)
        across = abs(_dot(_sub(p, a), (-u[1], u[0])))
        if not 0 < along < length:
            return False
        return across < r0 + (r1 - r0) * along / length - 1e-6

    return inside


@pytest.mark.parametrize("end,tubes", [("Rear", ("chainstay_l", "seat_stay_l")),
                                        ("Front", ("fork_blade_l",))])
def test_a_stay_hides_the_plate_under_it(end, tubes):
    """FR-18, FR-19: the dropout's lines are hidden where a stay's band covers them, as the stay
    is nearer the viewer. At straight untapered stays and blade, the band is a rectangle from
    the tang (the node for `plate`): no drawn line passes through it, and every point of the
    plate's rectangle outside it is drawn."""
    values = dict(straight_defaults(), **STRAIGHT_STAYS, **PLATES)
    frame, problems = check(values)
    assert problems == []
    page2 = compose.page2_view(frame, values)
    cx, cz = (frame.nodes[f"{end.lower()}_axle"][i] for i in (0, 2))
    w, h = PLATE_LENGTH / 2, PLATE_HEIGHT / 2
    corners = [(cx - w, cz - h), (cx + w, cz - h), (cx + w, cz + h), (cx - w, cz + h)]
    bands = []
    for name in tubes:  # plate: the band starts at the node
        t = tube_of(frame, name)
        a, b = frame.nodes[t.end], frame.nodes[t.start]
        bands.append(_band((a[0], a[2]), (b[0], b[2]), t.od / 2, t.od / 2))
    drawn = lines(page2.items, f"OutlineDropout{end}")
    assert all(not any(band(ln_mid) for band in bands) for ln_mid in
               (_at(ln.a, _sub(ln.b, ln.a), k / 10) for ln in drawn for k in range(1, 10)))
    sides = list(zip(corners, corners[1:] + corners[:1]))
    for p, q in sides:
        for k in range(0, 401):
            s = _at(p, _sub(q, p), k / 400)
            seen = any(math.dist(s, _closest(ln, s)) < 1e-6 for ln in drawn)
            assert seen == (not any(band(s) for band in bands)), s


def _closest(ln, p):
    d = _sub(ln.b, ln.a)
    k = max(0.0, min(1.0, _dot(_sub(p, ln.a), d) / _dot(d, d)))
    return _at(ln.a, d, k)


@pytest.mark.parametrize("design", ["plate, bent", "plate, wrap-around"])
def test_plate_is_a_rectangle_in_the_side_view(design):
    """FR-11, FR-18: with `plate` at both ends the Side view draws each plate as its 40 x 30
    mm rectangle centered on the axle (less what the stays hide): every drawn line is on one of
    its four sides, and the stays' outlines run to the node (the closing line there)."""
    values, frame, page2, _ = built(design)
    for end in ("rear", "front"):
        cx, cz = frame.nodes[f"{end}_axle"][0], frame.nodes[f"{end}_axle"][2]
        drawn = lines(page2.items, f"OutlineDropout{end.capitalize()}")
        assert drawn
        for ln in drawn:
            for p in (ln.a, ln.b):
                on_x = abs(abs(p[0] - cx) - PLATE_LENGTH / 2) < 1e-6 and abs(p[1] - cz) < 15 + 1e-6
                on_z = abs(abs(p[1] - cz) - PLATE_HEIGHT / 2) < 1e-6 and abs(p[0] - cx) < 20 + 1e-6
                assert on_x or on_z, (end, p)
        assert not [i for i in group(page2.items, f"OutlineDropout{end.capitalize()}")
                    if isinstance(i, Circle)]


# --- the along views and page 3's true-length views ----------------------------------------


ALONG = (("chainstay", "OutlineChainstayAlong", "CenterChainstayAlong"),
         ("seat_stay", "OutlineSeatStayAlong", "CenterSeatStayAlong"))


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("pair,outline,center", ALONG)
def test_along_views_end_at_the_tangs(design, pair, outline, center):
    """FR-19a: in each along view the stays' outlines end square at their tangs (the nodes for
    `plate`), as the Side view's do; a wrap-around, drawn whole, ends at both; each draws what
    the outline to the nodes drew beyond its closing lines, and the far ends are as before."""
    values, frame, page2, _ = built(design)
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    old = (chainstay_along(frame, side, rear_old=values["rear_old"],
                           dropout_thickness=values["dropout_thickness"],
                           bb_shell_od=values["bb_shell_od"],
                           bb_shell_width=values["bb_shell_width"])
           if pair == "chainstay" else seat_stay_along(frame, side)).items
    if tube_of(frame, f"{pair}_l").wrap_radius:  # the whole tube, its right dropout first
        groups = [("Wrap", [(f"{pair}_l", 1), (f"{pair}_r", 0)])]
    else:
        groups = [("L", [(f"{pair}_l", 1)]), ("R", [(f"{pair}_r", 1)])]
    for suffix, ends in groups:
        caps, cut = [], 0.0
        for name, which in ends:
            t = tube_of(frame, name)
            node, end, u = along_end(values, frame, name, page2.items, center + suffix, pair,
                                     which)
            caps.append(check_end(page2.items, outline + suffix, node, end, u,
                                  od_at_node(frame, t, t.end)))
            n_old, e_old, u_old = along_end(values, frame, name, old, center + suffix, pair,
                                            which)
            cut += removed(lines(old, outline + suffix), e_old, u_old, n_old)
        assert drawn_total(page2.items, outline + suffix, caps) == pytest.approx(
            drawn_total(old, outline + suffix, []) - cut, abs=1e-6), (design, suffix)


TRUE = (("chainstay_true", "Chainstay", "chainstay_l"),
        ("seat_stay_true", "SeatStay", "seat_stay_l"))


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("view,tag,name", TRUE)
def test_true_length_views_begin_at_the_tangs(design, view, tag, name):
    """FR-19: in page 3's true-length views the stay's outline begins square at its tang (the
    node for `plate`), a bent stay's developed strip too; a wrap-around's strip, from one dropout
    to the other, ends at the other's tang as well."""
    values, frame, _, page3 = built(design)
    items = page3[view].items
    t = tube_of(frame, name)
    kind = "Developed" if t.bends or t.wrap_radius else "True"
    node, end, u = true_end(values, items, f"Center{tag}{kind}", name)
    od = od_at_node(frame, t, t.end)
    check_end(items, f"Outline{tag}{kind}", node, end, u, od)
    if t.wrap_radius:
        [center] = group(items, f"Center{tag}{kind}")
        back = (-u[0], -u[1])
        check_end(items, f"Outline{tag}{kind}", center.b, _at(center.b, back, tang_of(
            values, "seat_stay_r")), back, od)


@pytest.mark.parametrize("design", [d for d in DESIGNS if "straight" not in d])
@pytest.mark.parametrize("view,tag,name", TRUE)
def test_bend_plane_views_begin_at_the_tangs(design, view, tag, name):
    """FR-19: the bend-plane views below a bent stay's strip begin square at its tang too (the
    node for `plate`): a closing line across the stay, as wide as the tube there, between 0.95
    and 1 times the tang distance from the node (the plane shows the end leg a little
    foreshortened), and nothing nearer the node."""
    values, frame, _, page3 = built(design)
    items = page3[view].items
    t = tube_of(frame, name)
    outline_tags = [i.tag for i in items if isinstance(i, Marked)
                    and re.fullmatch(f"Outline{tag}Bend\\d?", i.tag)]
    assert outline_tags
    for outline_tag in outline_tags:
        suffix = outline_tag.removeprefix(f"Outline{tag}Bend")
        [center] = group(items, f"Center{tag}Bend{suffix}")
        node, nxt = center.points[0], center.points[1]
        u = _unit(_sub(nxt, node))
        d = tang_of(values, name)
        od = od_at_node(frame, t, t.end)
        caps = [ln for ln in lines(items, outline_tag) if abs(_dot(_sub(ln.b, ln.a), u)) < 1e-6
                and math.dist(ln.a, ln.b) == pytest.approx(od, abs=1e-6)
                and abs(_dot(_sub(_at(ln.a, _sub(ln.b, ln.a), 0.5), node),
                             (-u[1], u[0]))) < 1e-6]
        near = [c for c in caps if 0.95 * d - 1e-6 <= _dot(_sub(_at(c.a, _sub(c.b, c.a), 0.5),
                                                              node), u) <= d + 1e-6]
        assert len(near) == 1, (outline_tag, len(caps))
        end = _at(near[0].a, _sub(near[0].b, near[0].a), 0.5)
        check_end(items, outline_tag, node, end, u, od)


# --- the stay note is gone ------------------------------------------------------------------


def test_no_stay_note_anywhere():
    """FR-20, FR-28: the note that the stays are drawn to the axle is gone: no constant in the
    sheet, no text on any page of the PDF, no line on the web page."""
    assert not hasattr(sheet, "STAY_NOTE")
    values = defaults()
    frame, _ = check(values)
    data = sheet.make_pdf(frame, values, "2026-12-05")
    for stream in pdf_tools.content_streams(data):
        text = " ".join(t for _, t, *_ in pdf_tools.text_runs(stream))
        assert "center to center to the axle" not in text
        assert "cut them to fit" not in text
    web = (ROOT / "web" / "index.html").read_text() + (ROOT / "web" / "app.js").read_text() \
        + (ROOT / "web" / "style.css").read_text()
    assert not re.search(r"stay-note|Stays are drawn center to center", web)
