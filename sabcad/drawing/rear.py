# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Rear triangle of a solved frame (FR-19, FR-22): page 3 of the layout sheet.

Four views, all at 1:1:

- dropout_side: the drive-side rear dropout in true shape, in the side plane (model x, z
  -> drawing x, y, as on page 2: the front is to the right), first on the page (FR-19). The
  right plate's outline from sabcad.dropouts (material, slot, and the hanger eye as a
  circle), hidden where a stay's band covers it, as the stay is nearer the viewer; each
  stay's projected centre line from the axle and its edges, from the tube end (square) to
  STAY_REACH out; the axle mark; and one dimension, the stay angle between the two centre
  lines. `plate` shows its 40 x 30 mm rectangle, with the stays drawn from the axle.
- plan: top-down, model (x, y) -> drawing (x, y), so the rider's left is up and the front
  is to the right. Both chainstays and both seat stays as centre lines and outlines (a
  straight stay projects to a band of its OD), the BB shell as a width x OD rectangle with
  the chainstay outlines ending on its rear face, a dropout plate on each side (FR-11,
  sabcad.dropouts: 40 mm long in x, centred on the axle, inner face at y = +-rear_old/2,
  dropout_thickness thick outward), an axle mark, and the dimensions O.L.D. (between the
  plates' inner faces), the chainstay and seat stay spacings at the dropouts (stacked
  behind the dropouts, STACK_STEP apart, smallest span innermost), the chainstay spacing
  at the BB (in front of the shell) and the seat stay spacing at the top (next to the seat
  stay junction). Labelled "O.L.D. <value>mm" and "<value>mm" (FR-18).
- chainstay_true / seat_stay_true: the left stay in its own plane, the vertical plane
  that contains the stay (and so the vertical through its rear end). Drawing coordinates:
  x = horizontal distance from the stay's rear (dropout) end, measured along the stay's
  top-down direction; y = model z. The drawn length is therefore the true 3D length and
  the drawn slope the stay's angle to horizontal. Each view has the centre line, both
  outline edges, an axle mark at the dropout end, the length dimension "<L>mm" and the
  angle to horizontal "<A>°", measured at the dropout end from a horizontal ray pointing
  forward. The seat stay's view also shows its top end as built (FR-5a,
  sabcad.stay_tops), its dropout end left open as the chainstay's are:
  - capped: the outline ends on the cap line, the cap plane's trace through the top node,
    turned the cap angle from square toward level; butted: square at the node;
  - its length to tip, the dropout end to the tip's place along the stay, "TIP <T>mm", stacked
    STACK_STEP from the centre-to-centre length, the shorter one innermost; its extension
    line at the tip starts on the stay's edge, at the farther corner's side (FR-18);
  - capped, the cap angle "<a>°" measured from square, on the side away from the lengths:
    a line square to the stay and the cap line, an arc between them (none at 0°) and the
    label beside the square line. Butted has no cap angle.

Every group is a marked-content sequence (Centre*, Outline*, Axle*, Dim*), as on page 2.
In each view, dimension and extension lines are broken where they would pass behind
another dimension's label (FR-18, dims.break_dim_lines).
"""

import math
from typing import NamedTuple

from sabcad.drawing.dims import (
    BREAK_CLEAR,
    EXT_GAP,
    angle_dim,
    axle_mark,
    break_dim_lines,
    deg_label,
    label_at,
    linear_dim,
    mm_label,
)
from sabcad.drawing.primitives import (
    Arc,
    Circle,
    Line,
    Marked,
    Point,
    Polyline,
    View,
    bbox,
    text_box,
)
from sabcad.drawing.side import _Body, _outline, _tube_body
from sabcad.dropouts import (
    HANGER_HOLE_D,
    PLATE,
    PLATE_HEIGHT,
    PLATE_LENGTH,
    REAR_STYLES,
    drawing_facets,
    dropout_shape,
    hidden_by,
    outline_segments,
    plate_mid,
    shape_polygons,
    tube_band,
    band_pieces,
    tube_end,
)
from sabcad.model import Frame
from sabcad.stay_tops import built_cap_angle, cap_offset

DIM_GAP = 15.0  # first dimension line this far from the feature it measures
# Stacked parallel dimension lines this far apart (FR-18): their labels, enlarged on
# screen at the whole-drawing view (FR-28), still clear each other.
STACK_STEP = 24.0
CLEAR = 3.0  # a dimension kept this far from the BB shell zone
TRUE_OFFSET = 12.0  # length dimension this far beyond the stay's outline
ANGLE_RADIUS = 120.0
RAY_PAST = 5.0  # an angle's rays run this far past its arc
CAP_REACH = 15.0  # the cap angle's arc this far beyond where the cap meets the stay's edge
ZERO_ANGLE = 1e-6  # degrees: an angle this small is drawn as zero, with no arc
STAY_REACH = 80.0  # the dropout view's stays are drawn this far from the axle [P]
STAY_ANGLE_RADIUS = 60.0  # the stay angle's arc [P]


class _Top(NamedTuple):
    """The seat stay's top end (FR-5a): its cap angle from square, in degrees (None when
    butted: square at the node, no cap angle), and its length to tip."""

    cap: float | None
    tip: float


def _xy(p) -> Point:
    return (p[0], p[1])


def _at(p: Point, d: Point, k: float) -> Point:
    """The point k along the unit direction d from p."""
    return (p[0] + k * d[0], p[1] + k * d[1])


def _direction(deg: float) -> Point:
    return (math.cos(math.radians(deg)), math.sin(math.radians(deg)))


def _rect(cx: float, cy: float, w: float, h: float) -> Polyline:
    return Polyline([(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2),
                     (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)], "outline", closed=True)


def _across(x_feature: float, x_line: float, span: float, label: str) -> list:
    """Dimension of `span` across y (symmetric about y = 0), its line at x_line."""
    a, b = (x_feature, -span / 2), (x_feature, span / 2)
    return linear_dim(a, b, x_feature - x_line, label, direction=(0, 1))


def rear_views(frame: Frame, *, rear_old: float, dropout_thickness: float,
               bb_shell_od: float, bb_shell_width: float, ss_top_style: str,
               ss_cap_angle: float, rear_dropout: str) -> list[View]:
    """[dropout_side, plan, chainstay_true, seat_stay_true] for `frame` (FR-19).

    The Frame carries no O.L.D., dropout or BB shell sizes, nor the seat stays' top style
    and cap angle (FR-5a); make_pdf passes them from the design's values, with the rear
    dropout style (FR-11). A style other than those in sabcad.stay_tops.STYLES, or a
    rear_dropout other than sabcad.dropouts.REAR_STYLES, is a ValueError.
    """
    if rear_dropout not in REAR_STYLES:
        raise ValueError(f"rear_dropout must be one of {', '.join(REAR_STYLES)}, "
                         f"got {rear_dropout!r}.")
    top = _Top(built_cap_angle(ss_top_style, ss_cap_angle), frame.numbers["seat_stay_tip"])
    return [_dropout_side(frame, rear_dropout, rear_old, dropout_thickness),
            _plan(frame, rear_old, dropout_thickness, bb_shell_od, bb_shell_width),
            _true_view(frame, "chainstay_l", "Chainstay"),
            _true_view(frame, "seat_stay_l", "SeatStay", top)]


def _side(p) -> Point:
    """A model point in the side plane: (x, z)."""
    return (p[0], p[2])


def _direction_deg(frame: Frame, dropout: str, far: str) -> float:
    """The angle, from +x, of the side projection of the dropout node to the far node."""
    a, b = _side(frame.nodes[dropout]), _side(frame.nodes[far])
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def stay_angle(frame: Frame) -> float:
    """The stay angle theta, in degrees: between the side projections of the left chainstay
    (dropout to BB) and the left seat stay (dropout to top), at the axle (FR-19). The right
    stays mirror them, so the side does not matter."""
    turn = abs(_direction_deg(frame, "cs_dropout_l", "cs_bb_l")
               - _direction_deg(frame, "ss_dropout_l", "ss_top_l")) % 360.0
    return min(turn, 360.0 - turn)


class _Stub(NamedTuple):
    """A stay's stub in the side plane: from the axle along the unit `u` to `reach`; its
    edges run from `begin` (the tube end, or the axle for `plate`) to `reach`, along the
    stay's `body`, the stay from the axle to its far node with its profile."""

    axle: Point
    u: Point
    begin: float
    reach: float
    body: _Body


def _stub(frame: Frame, tube: str, plate: bool) -> _Stub:
    t = next(t for t in frame.tubes if t.name == tube)
    axle, far = _side(frame.nodes[t.end]), _side(frame.nodes[t.start])
    run = math.dist(axle, far)
    if run <= 0:
        raise ValueError(f"The {tube} has no length in the side plane.")
    u = ((far[0] - axle[0]) / run, (far[1] - axle[1]) / run)
    begin = 0.0 if plate else math.dist(axle, _side(tube_end(frame, tube)))
    reach = min(STAY_REACH, run)  # a stay shorter than the stub stops at its far node
    if begin >= reach:
        raise ValueError(f"The {tube} is no longer than its dropout tang.")
    return _Stub(axle, u, begin, reach, _stay_body(frame, t, axle, far))


def _stay_body(frame: Frame, tube, rear: Point, other: Point) -> _Body:
    """The stay drawn from its dropout end `rear` to its other end `other`, with its
    profile (the tubes run from the other end to the dropout end)."""
    body = _tube_body(frame, tube, other, rear)
    if body.profile is None:
        return _Body(rear, other, tube.od / 2)
    length = body.length
    return _Body(rear, other, tube.od / 2,
                 [(length - d, r) for d, r in reversed(body.profile)])


def _dropout_side(frame: Frame, style: str, old: float, thickness: float) -> View:
    """The drive-side rear dropout in true shape, with the stays' stubs and the stay angle
    (FR-19, FR-22)."""
    plate = style == PLATE
    start = "node" if plate else "tang"
    stubs = {name: _stub(frame, f"{name}_r", plate) for name in ("chainstay", "seat_stay")}
    axle = _side(frame.nodes["rear_axle"])

    circles: list = []
    if plate:
        w, h = PLATE_LENGTH / 2, PLATE_HEIGHT / 2
        corners = [(axle[0] - w, axle[1] - h), (axle[0] + w, axle[1] - h),
                   (axle[0] + w, axle[1] + h), (axle[0] - w, axle[1] + h)]
        segments = list(zip(corners, corners[1:] + corners[:1]))
    else:
        shape = dropout_shape("rear", style, "r", frame, old=old, thickness=thickness)
        facets = drawing_facets(max(d.r for hull in shape.pieces + shape.cutouts for d in hull))
        pieces, cutouts = shape_polygons(shape, facets)
        # The first cut-out is the slot; the others are the hanger's eye hole, drawn as a
        # circle so that no polygon edge meets it.
        segments = outline_segments(pieces, cutouts[:1])
        circles = [Circle(hole[0].centre, HANGER_HOLE_D / 2, "outline")
                   for hole in shape.cutouts[1:]]
    bands = [tube_band(frame, f"{name}_r", start=start) for name in stubs]
    covers = [piece for band in bands for piece in band_pieces(band)]  # each convex
    outline = [Line(a, b, "outline") for a, b in hidden_by(segments, covers)] + circles

    items: list = [Marked("OutlineDropoutSide", outline)]
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        stub = stubs[name]
        items.append(Marked(f"Centre{tag}Side",
                            [Line(axle, _at(axle, stub.u, stub.reach), "centre")]))
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        items.append(Marked(f"Outline{tag}Side", _stub_edges(stubs[name])))
    items.append(Marked("AxleDropoutSide", axle_mark(axle)))
    items.append(Marked("DimStayAngle", _stay_angle_dim(frame, stubs, axle)))
    return View("dropout_side", break_dim_lines(items))


def _stub_edges(stub: _Stub) -> list:
    """The stay's two edges, an OD apart, from `begin` to `reach` along its profile, with a
    square line across the beginning."""
    edges = [[p for _, p in stub.body.edge_points(side, stub.begin, stub.reach)]
             for side in (1, -1)]
    return [Line(p, q, "outline") for edge in edges for p, q in zip(edge, edge[1:])
            ] + [Line(edges[0][0], edges[1][0], "outline")]


def _stay_angle_dim(frame: Frame, stubs: dict, axle: Point) -> list:
    """The arc of STAY_ANGLE_RADIUS between the stays' centre lines at the axle, and the
    angle's label, horizontal, beyond the arc (FR-18, no prefix). A stay too short to reach
    the arc has its centre line continued, as a dimension ray, RAY_PAST beyond it."""
    angle = stay_angle(frame)
    low, high = sorted((_direction_deg(frame, "cs_dropout_l", "cs_bb_l"),
                        _direction_deg(frame, "ss_dropout_l", "ss_top_l")))
    if high - low > 180.0:  # the shorter way round, across the +-180 degree cut
        low, high = high, low + 360.0
    items: list = []
    for stub in stubs.values():
        end = STAY_ANGLE_RADIUS + RAY_PAST
        if stub.reach < end:
            items.append(Line(_at(axle, stub.u, stub.reach), _at(axle, stub.u, end), "dim"))
    if angle > ZERO_ANGLE:
        items += angle_dim(axle, low, high, STAY_ANGLE_RADIUS, deg_label(angle))
    return items


def _plan(frame: Frame, rear_old: float, thickness: float, shell_od: float,
          shell_width: float) -> View:
    n = frame.nodes
    tubes = {t.name: t for t in frame.tubes}
    bb = _xy(n["bb"])
    # The shell as a "tube" along y: its two edges are the rectangle's rear and front faces.
    shell = _Body((bb[0], bb[1] - shell_width / 2), (bb[0], bb[1] + shell_width / 2),
                  shell_od / 2)

    items: list = []
    seat_stays: list[_Body] = []
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        for side in "lr":
            t = tubes[f"{name}_{side}"]
            body = _tube_body(frame, t, _xy(n[t.start]), _xy(n[t.end]))
            if name == "seat_stay":
                seat_stays.append(body)
            suffix = side.upper()
            items.append(Marked(f"Centre{tag}{suffix}", [Line(body.a, body.b, "centre")]))
            start = shell if name == "chainstay" else None
            items.append(Marked(f"Outline{tag}{suffix}", _outline(body, start=start)))
    items.append(Marked("OutlineBbShell", [_rect(bb[0], bb[1], shell_od, shell_width)]))
    axle = _xy(n["rear_axle"])
    plate_y = plate_mid(rear_old, thickness)
    for side, sign in (("L", 1), ("R", -1)):
        items.append(Marked(f"OutlineDropout{side}",
                            [_rect(axle[0], sign * plate_y, PLATE_LENGTH, thickness)]))
    items.append(Marked("AxleRear", axle_mark(axle)))

    # Behind the dropouts, stacked outwards from the smallest span.
    spans = sorted([(rear_old, "Old", "O.L.D. "),
                    (n["cs_dropout_l"][1] - n["cs_dropout_r"][1], "CsDropout", ""),
                    (n["ss_dropout_l"][1] - n["ss_dropout_r"][1], "SsDropout", "")])
    x_feature = axle[0] - PLATE_LENGTH / 2
    x_line = x_feature - DIM_GAP
    for span, tag, prefix in spans:
        items.append(Marked("Dim" + tag,
                            _across(x_feature, x_line, span, prefix + mm_label(span))))
        x_line -= STACK_STEP

    # In front of the shell.
    front = bb[0] + shell_od / 2
    cs_bb = n["cs_bb_l"][1] - n["cs_bb_r"][1]
    cs_bb_line = front + DIM_GAP
    dim_cs_bb = Marked("DimCsBb", _across(front, cs_bb_line, cs_bb, mm_label(cs_bb)))
    items.append(dim_cs_bb)
    items.append(Marked("DimSsTop", _ss_top(n, (bb[0] - shell_od / 2, bbox([dim_cs_bb])[2]),
                                            cs_bb_line, seat_stays)))
    return View("plan", break_dim_lines(items))


def _ss_top(n: dict, zone: tuple[float, float], cs_bb_line: float,
            stays: list[_Body]) -> list:
    """The seat stay spacing at the top, next to the seat stay junction: in front of it if
    the whole dimension stays clear of the BB shell zone (shell rear face to the far end of
    the chainstay spacing at the BB, whose line is at x = cs_bb_line), else behind it, else
    in front of the zone. Next to the junction its label must also keep BREAK_CLEAR from
    the seat stays' bodies `stays`: behind it, stays close together leave the label no room
    between them. In front of the zone it is stacked at least STACK_STEP from the chainstay
    spacing's line, as stacked parallel dimensions are (FR-18)."""
    x_top = n["ss_top_l"][0]
    span = n["ss_top_l"][1] - n["ss_top_r"][1]
    label = mm_label(span)
    bands = [_band(stay, BREAK_CLEAR) for stay in stays]
    for x_line in (x_top + DIM_GAP, x_top - DIM_GAP):
        dim = _across(x_top, x_line, span, label)
        lo, _, hi, _ = bbox(dim)
        box = text_box(dim[-1])  # linear_dim's label comes last
        if ((hi + CLEAR <= zone[0] or lo - CLEAR >= zone[1])
                and all(_apart(box, band) for band in bands)):
            return dim
    return _across(x_top, max(zone[1] + DIM_GAP, cs_bb_line + STACK_STEP), span, label)


def _band(body: _Body, grow: float) -> list[Point]:
    """The corners of the body's band, grown sideways by `grow`."""
    wide = _Body(body.a, body.b, body.r + grow)
    (a_left, b_left), (a_right, b_right) = wide.edge(1), wide.edge(-1)
    return [a_left, b_left, b_right, a_right]


def _apart(p: list[Point], q: list[Point]) -> bool:
    """Whether the convex polygons p and q (corners in order) do not overlap: some edge of
    one has the other wholly on its far side (the separating axis test)."""
    for poly in (p, q):
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            nx, ny = y0 - y1, x1 - x0
            on_p, on_q = [nx * x + ny * y for x, y in p], [nx * x + ny * y for x, y in q]
            if max(on_p) <= min(on_q) or max(on_q) <= min(on_p):
                return True
    return False


def _true_view(frame: Frame, tube: str, tag: str, top: _Top | None = None) -> View:
    """The stay `tube` in its own vertical plane. With `top`, the seat stay's top end as
    built, its length to tip and cap angle (FR-5a); without, both ends left open."""
    n = frame.nodes
    t = next(t for t in frame.tubes if t.name == tube)
    other3, rear3 = n[t.start], n[t.end]  # stays run from the front end to the dropout
    horizontal = math.hypot(other3[0] - rear3[0], other3[1] - rear3[1])
    rear, other = (0.0, rear3[2]), (horizontal, other3[2])
    body = _stay_body(frame, t, rear, other)  # its normal n points up: horizontal > 0
    length = body.length

    # The angle to horizontal is drawn at the dropout end: a horizontal ray forward and an
    # arc to the stay. The length dimensions go on the stay's other side, and the angle
    # label on the ray's side away from the stay (above it for a falling or flat stay).
    rises = other[1] > rear[1]
    angle = math.degrees(math.atan2(abs(other[1] - rear[1]), horizontal))
    side = 1.0 if rises else -1.0  # length dimensions: left of rear->other if rising
    offset = side * (body.r + TRUE_OFFSET)
    if top is None:
        outline = _outline(body)
        lengths = [Marked(f"Dim{tag}True", linear_dim(rear, other, offset, mm_label(length)))]
    else:
        outline = _top_end(body, top.cap or 0.0)
        lengths = _stay_lengths(body, top, offset, tag)
    items: list = [Marked(f"Centre{tag}True", [Line(rear, other, "centre")]),
                   Marked(f"Outline{tag}True", outline),
                   Marked(f"Axle{tag}True", axle_mark(rear)),
                   *lengths]

    angle_items: list = []
    if angle > ZERO_ANGLE:
        start, end = (0.0, angle) if rises else (-angle, 0.0)
        angle_items += [Line(rear, (rear[0] + ANGLE_RADIUS + RAY_PAST, rear[1]), "dim"),
                        Arc(rear, ANGLE_RADIUS, start, end, "dim")]
    if rises:
        at, away = (ANGLE_RADIUS, rear[1]), (0, -1)
    else:  # clear of the stay's upper edge, which is on the ray when the stay is flat
        at, away = (ANGLE_RADIUS, rear[1] + body.r), (0, 1)
    angle_items.append(label_at(at, away, deg_label(angle)))
    items.append(Marked(f"Dim{tag}Angle", angle_items))
    if top is not None and top.cap is not None:
        items.append(Marked(f"Dim{tag}CapAngle", _cap_angle(body, -side, top.cap)))
    return View(f"{tube.removesuffix('_l')}_true", break_dim_lines(items))


def _top_end(body: _Body, cap: float) -> list:
    """The stay's outline with its top end as built (FR-5a, sabcad.stay_tops): on the cap
    line through the top node, turned `cap` degrees from square toward level. So the upper
    edge (+n) ends (OD/2) tan(cap) short of the node, the lower edge as far past it, and the
    cap joins them (sabcad.stay_tops.cap_offset); 0 is square at the node. The dropout end
    is left open."""
    k = cap_offset(2 * body.r_at(body.length), cap)  # the cap is on the top end's diameter
    (upper_start, upper_node), (lower_start, lower_node) = body.edge(1), body.edge(-1)
    upper_end, lower_end = _at(upper_node, body.u, -k), _at(lower_node, body.u, k)
    if body.profile is None:
        return [Line(upper_start, upper_end, "outline"),
                Line(lower_start, lower_end, "outline"), Line(upper_end, lower_end, "outline")]
    # A tapered stay: each edge follows the profile up to the cap line.
    upper = [p for _, p in body.edge_points(1, 0.0, body.length - k)][:-1] + [upper_end]
    lower = [p for _, p in body.edge_points(-1)] + [lower_end]
    return [Line(p, q, "outline") for edge in (upper, lower) for p, q in zip(edge, edge[1:])
            if math.dist(p, q) > 1e-9] + [Line(upper_end, lower_end, "outline")]


def _stay_lengths(body: _Body, top: _Top, offset: float, tag: str) -> list:
    """The stay's centre-to-centre length and its length to tip (FR-5a), both measured
    along the stay from its dropout end: the first `offset` from the stay, the second
    STACK_STEP further out, or the other way round when the tip is the shorter, so that
    neither's extension line crosses the other's dimension line. Equal (within float noise,
    1e-9 mm), the centre-to-centre length is innermost. The centre-to-centre length reads
    "<L>mm", the length to tip "TIP <T>mm": stacked, a bare number would be ambiguous
    (FR-18). The prefix is in capitals, without descenders, so the label enlarged on screen
    grows away from its line (FR-28).

    Extension lines start at what they measure (FR-18): the dropout end and the top node on
    the centre line; the tip on the stay's edge on the side of the corner that reaches
    farther (the lower edge, -n, for a positive cap angle), at the tip's place along the
    axis. That is the corner itself unless the tip is on the mitre, which is not drawn. A
    square end (cap angle 0, or butted) has it on the dimension's side."""
    rear, cap = body.a, top.cap or 0.0
    edge = -math.copysign(1.0, cap) if abs(cap) > ZERO_ANGLE else math.copysign(1.0, offset)
    tip_point = _at(_at(rear, body.u, top.tip), body.n, edge * body.r_at(top.tip))
    lengths = [(mm_label(body.length), body.b, f"Dim{tag}True"),
               ("TIP " + mm_label(top.tip), tip_point, f"Dim{tag}Tip")]
    if top.tip < body.length - 1e-9:
        lengths.reverse()
    step = math.copysign(STACK_STEP, offset)
    return [Marked(name, linear_dim(rear, end, offset + i * step, label, direction=body.u))
            for i, (label, end, name) in enumerate(lengths)]


def _cap_angle(body: _Body, away: float, cap: float) -> list:
    """The cap angle `cap`, measured from square (FR-5a, FR-18), on the stay's `away` side
    (+1: +n): a line square to the stay and the cap line, each from just beyond the outline
    (EXT_GAP) to RAY_PAST beyond the arc; the arc on the top node between them, CAP_REACH
    beyond where the cap meets the stay's edge; and the label beside the square line, on
    its side away from the cap line, as the angle to horizontal's is. At 0° the two lines
    are one and there is no arc; the label goes where a negative angle's would (ahead of
    a rising stay)."""
    node, r = body.b, body.r_at(body.length)  # the top end's radius
    square = math.degrees(math.atan2(away * body.n[1], away * body.n[0]))
    to_edge = r / math.cos(math.radians(cap))  # the node to the cap's end, along the cap
    radius = to_edge + CAP_REACH

    def ray(deg: float, start: float) -> Line:
        d = _direction(deg)
        return Line(_at(node, d, start + EXT_GAP), _at(node, d, radius + RAY_PAST), "dim")

    # The cap line runs along cos(cap) n - sin(cap) u: n turned counter-clockwise by the
    # cap angle (n turned a quarter turn is -u). So on either side the cap line is the
    # square line turned counter-clockwise by the cap angle.
    items: list = [ray(square, r)]
    if abs(cap) > ZERO_ANGLE:
        items += [ray(square + cap, to_edge),
                  Arc(node, radius, min(square, square + cap), max(square, square + cap), "dim")]
    beside = square - 90 if cap > ZERO_ANGLE else square + 90  # away from the cap line
    items.append(label_at(_at(node, _direction(square), radius), _direction(beside),
                          deg_label(cap)))
    return items

