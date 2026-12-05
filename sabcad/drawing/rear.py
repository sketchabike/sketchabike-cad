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
from dataclasses import replace
from typing import NamedTuple

from sabcad.curves import bend_axes, leg_direction, path_of
from sabcad.drawing.bends import bend_rows
from sabcad.drawing.dims import (
    BREAK_CLEAR,
    EXT_GAP,
    _broken_line,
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
    Text,
    View,
    arc_points,
    bbox,
    item_points,
    text_box,
    translate,
)
from sabcad.drawing.side import _Body, _Curved, _outline, _tube_body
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
    _toward,
)
from sabcad.model import Frame
from sabcad.stay_tops import built_cap_angle, cap_offset
from sabcad.tube_shape import Arc as ArcPiece
from sabcad.tube_shape import Line as LinePiece
from sabcad.tube_shape import Path as CentrePath
from sabcad.wrap import tube_wrap

DIM_GAP = 15.0  # first dimension line this far from the feature it measures
# Stacked parallel dimension lines this far apart (FR-18): their labels, enlarged on
# screen at the whole-drawing view (FR-28), still clear each other.
STACK_STEP = 24.0
# Stacked dimensions of a bend-plane view: room between the lines for the inner label, enlarged
# on screen (FR-28), with 4 px (8 mm at 0.49 px per mm) of margin for the browser's own glyphs.
BEND_STACK = 40.0
# Room for a label enlarged on screen (FR-28): a label of a stay's true-length view that grows
# toward a line or the stay keeps this far from it, so that at the whole-drawing view it clears
# it by 2 px. The label is 9 px tall and the views are shown at 0.49 px per mm or more (the
# default 1280 x 720 window, the widest drawing: bent stays), so it is up to 9 / 0.49 = 18.4 mm
# tall; with the baseline's rise above the line (TRUE_LABEL_GAP + 0.875 = 6.9 mm) and 2 px
# (4.1 mm), 29.4 mm, rounded up to 30.
LABEL_ROOM = 30.0
# The gap from a dimension line to its label's box in a stay's true-length view. On screen the
# label's ink is 2 px (4.1 mm at 0.49 px per mm) clear of the line and of the extension
# lines' ends, which pass the line by EXT_OVERSHOOT (2 mm): 0.875 + gap - 2 >= 4.1; 8 mm keeps
# 4 px at 0.6 px per mm (the browser's glyphs may differ from the core's estimate).
TRUE_LABEL_GAP = 8.0
CLEAR = 3.0  # a dimension kept this far from the BB shell zone
TRUE_OFFSET = 12.0  # length dimension this far beyond the stay's outline
ANGLE_RADIUS = 120.0
RAY_PAST = 5.0  # an angle's rays run this far past its arc
CAP_REACH = 15.0  # the cap angle's arc this far beyond where the cap meets the stay's edge
ZERO_ANGLE = 1e-6  # degrees: an angle this small is drawn as zero, with no arc
STAY_REACH = 80.0  # the dropout view's stays are drawn this far from the axle [P]
STAY_ANGLE_RADIUS = 60.0  # the stay angle's arc [P]
STRIP_GAP = 40.0  # a bent stay's bend-plane views this far below its developed strip [P]
TICK_PAST = 3.0  # a developed strip's arc ticks reach this far past the strip's edges [P]
BEND_DIM_GAP = LABEL_ROOM  # the first bend dimension this far from the curve [P]
# A bend label is placed to clear every other label, the heading and every line of its view, with
# the label enlarged to 9 px and 4 px of clear room at the smallest scale the whole-drawing view
# shows a stay's views at (0.49 px per mm today, as LABEL_ROOM; the later tabs show them at 0.60
# or more), so it clears them at true size too (FR-18, FR-28).
BEND_FIT_SCALE = 0.49
BEND_LABEL_SIZE = 9.0 / BEND_FIT_SCALE
BEND_LABEL_CLEAR = 4.0 / BEND_FIT_SCALE + 0.1
JOIN_STUB = 50.0  # a wrap's join view shows this much of the stay before it, and of the ring after [P]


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


def _unit2(p: Point, q: Point) -> Point:
    d = math.dist(p, q)
    return ((q[0] - p[0]) / d, (q[1] - p[1]) / d)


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
    """[dropout_side, plan, chainstay_true, seat_stay_true] for `frame` (FR-19); the bend
    table (sabcad.drawing.bends) is sheet furniture, added by make_pdf and not shown on screen.

    The Frame carries no O.L.D., dropout or BB shell sizes, nor the seat stays' top style
    and cap angle (FR-5a); make_pdf passes them from the design's values, with the rear
    dropout style (FR-11). A style other than those in sabcad.stay_tops.STYLES, or a
    rear_dropout other than sabcad.dropouts.REAR_STYLES, is a ValueError.
    """
    if rear_dropout not in REAR_STYLES:
        raise ValueError(f"rear_dropout must be one of {', '.join(REAR_STYLES)}, "
                         f"got {rear_dropout!r}.")
    wrapped = any(t.wrap_radius for t in frame.tubes)  # no top to cap, so no tip
    top = None if wrapped else _Top(built_cap_angle(ss_top_style, ss_cap_angle),
                                    frame.numbers["seat_stay_tip"])
    return [_dropout_side(frame, rear_dropout, rear_old, dropout_thickness),
            _plan(frame, rear_old, dropout_thickness, bb_shell_od, bb_shell_width),
            _stay_view(frame, "chainstay_l", "Chainstay"),
            _stay_view(frame, "seat_stay_l", "SeatStay", top)]


def second_row(frame: Frame) -> tuple[str, ...]:
    """The names of the views that go in a second row under the others, on page 3 and the Rear
    tab: with a wrap-around seat stay, its developed strip, which is the whole wrap's length
    (a metre or more), and the bend table that goes with it. None otherwise, so no other
    design's layout changes."""
    if any(t.wrap_radius for t in frame.tubes):
        return ("seat_stay_true", "bend_table")
    return ()


def _side(p) -> Point:
    """A model point in the side plane: (x, z)."""
    return (p[0], p[2])


def _direction_deg(frame: Frame, dropout: str, far: str) -> float:
    """The angle, from +x, of the side projection of the dropout node to the far node."""
    a, b = _side(frame.nodes[dropout]), _side(frame.nodes[far])
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


def _stay_deg(frame: Frame, tube: str, dropout: str, far: str) -> float:
    """The angle, from +x, of the side projection of the stay `tube` where it leaves the
    dropout: toward its far node, or along its end leg when it bends."""
    t = next(t for t in frame.tubes if t.name == tube)
    if not t.bends and not t.wrap_radius:
        return _direction_deg(frame, dropout, far)
    d = leg_direction(frame.nodes, t, at_dropout=True)
    return math.degrees(math.atan2(d[2], d[0]))


def stay_angle(frame: Frame) -> float:
    """The stay angle theta, in degrees: between the side projections of the left chainstay
    (dropout to BB) and the left seat stay (dropout to top), at the axle (FR-19). The right
    stays mirror them, so the side does not matter."""
    turn = abs(_stay_deg(frame, "chainstay_l", "cs_dropout_l", "cs_bb_l")
               - _stay_deg(frame, "seat_stay_l", "ss_dropout_l", "ss_top_l")) % 360.0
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
    if t.bends or t.wrap_radius:  # drawn along its centre line, as far as STAY_REACH of the drawing
        body = _stay_body(frame, t, axle, far)
        begin = 0.0 if plate else math.dist(frame.nodes[t.end], tube_end(frame, tube))
        reach = body.distance_at(STAY_REACH)
        if begin >= reach:
            raise ValueError(f"The {tube} is no longer than its dropout tang.")
        return _Stub(axle, body.samples[0][2], begin, reach, body)
    run = math.dist(axle, far)
    if run <= 0:
        raise ValueError(f"The {tube} has no length in the side plane.")
    u = ((far[0] - axle[0]) / run, (far[1] - axle[1]) / run)
    begin = 0.0 if plate else math.dist(axle, _side(tube_end(frame, tube)))
    reach = min(STAY_REACH, run)  # a stay shorter than the stub stops at its far node
    if begin >= reach:
        raise ValueError(f"The {tube} is no longer than its dropout tang.")
    return _Stub(axle, u, begin, reach, _stay_body(frame, t, axle, far))


def _stay_body(frame: Frame, tube, rear: Point, other: Point, curved: bool = True) -> _Body:
    """The stay drawn from its dropout end `rear` to its other end `other`, with its
    profile (the tubes run from the other end to the dropout end). A bent stay is drawn along
    its centre line in the side plane (from its dropout node), unless not `curved`: then
    straight, as long as it is, `rear` to `other`."""
    body = _tube_body(frame, tube, other, rear, curved=curved)
    if body.curved:
        return body.reversed()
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
    covers = []  # each convex
    for name in stubs:
        if stubs[name].body.curved:
            covers += bent_covers(frame, f"{name}_r", start=start)
        else:
            covers += band_pieces(tube_band(frame, f"{name}_r", start=start))
    outline = [Line(a, b, "outline") for a, b in hidden_by(segments, covers)] + circles

    items: list = [Marked("OutlineDropoutSide", outline)]
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        stub = stubs[name]
        centre = (Polyline(stub.body.centre_points(0.0, stub.reach), "centre")
                  if stub.body.curved else Line(axle, _at(axle, stub.u, stub.reach), "centre"))
        items.append(Marked(f"Centre{tag}Side", [centre]))
    for name, tag in (("chainstay", "Chainstay"), ("seat_stay", "SeatStay")):
        items.append(Marked(f"Outline{tag}Side", _stub_edges(stubs[name])))
    items.append(Marked("AxleDropoutSide", axle_mark(axle)))
    items.append(Marked("DimStayAngle", _stay_angle_dim(frame, stubs, axle)))
    return View("dropout_side", break_dim_lines(items))


def bent_covers(frame: Frame, tube: str, *, start: str) -> list[list[Point]]:
    """The convex counter-clockwise pieces that cover a bent stay's side-plane band, from
    `start` ("tang": the tube's end, or "node": the dropout node) to its far node: a
    quadrilateral between each two samples of its centre line, as wide as the tube there.
    Each runs SEAM_OVERLAP past its ends along its edges, so that a segment lying across
    where two meet is inside one of them (as sabcad.dropouts.band_pieces does)."""
    from sabcad.dropouts import SEAM_OVERLAP
    t = next(t for t in frame.tubes if t.name == tube)
    if start not in ("tang", "node"):
        raise ValueError(f"Unknown band start {start!r}.")
    body = _stay_body(frame, t, None, None)
    begin = math.dist(frame.nodes[t.end], tube_end(frame, tube)) if start == "tang" else 0.0
    right, left = (body.edge_points(side, begin, body.length) for side in (-1, 1))
    pieces = []
    for (_, r0), (_, r1), (_, l0), (_, l1) in zip(right, right[1:], left, left[1:]):
        if math.dist(r0, r1) < 1e-9 or math.dist(l0, l1) < 1e-9:
            continue
        k = SEAM_OVERLAP
        pieces.append([_toward(r0, r1, k), _toward(r1, r0, k),
                       _toward(l1, l0, k), _toward(l0, l1, k)])
    return pieces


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
    low, high = sorted((_stay_deg(frame, "chainstay_l", "cs_dropout_l", "cs_bb_l"),
                        _stay_deg(frame, "seat_stay_l", "ss_dropout_l", "ss_top_l")))
    if high - low > 180.0:  # the shorter way round, across the +-180 degree cut
        low, high = high, low + 360.0
    items: list = []
    for stub in stubs.values():
        end = STAY_ANGLE_RADIUS + RAY_PAST
        if stub.body.curved:  # the ray goes on from where the drawn stub ends
            tip = stub.body.centre_points(0.0, stub.reach)
            shown = math.dist(axle, tip[-1])
            if shown < end:
                d = _unit2(tip[-2], tip[-1])
                items.append(Line(tip[-1], _at(tip[-1], d, end - shown), "dim"))
        elif stub.reach < end:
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
            if t.wrap_radius and side == "r":  # one tube: drawn whole, with the left
                continue
            body = _tube_body(frame, t, _xy(n[t.start]), _xy(n[t.end]), axes=(0, 1))
            if name == "seat_stay":
                seat_stays.append(body)
            suffix = "Wrap" if t.wrap_radius else side.upper()
            items.append(Marked(f"Centre{tag}{suffix}", body.centre_items()))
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
    bands = [piece for stay in stays for piece in _bands(stay, BREAK_CLEAR)]
    for x_line in (x_top + DIM_GAP, x_top - DIM_GAP):
        dim = _across(x_top, x_line, span, label)
        lo, _, hi, _ = bbox(dim)
        box = text_box(dim[-1])  # linear_dim's label comes last
        if ((hi + CLEAR <= zone[0] or lo - CLEAR >= zone[1])
                and all(_apart(box, band) for band in bands)):
            return dim
    return _across(x_top, max(zone[1] + DIM_GAP, cs_bb_line + STACK_STEP), span, label)


def _bands(body: _Body, grow: float) -> list[list[Point]]:
    """The convex pieces of the body's band, grown sideways by `grow`: the band of a straight
    body, else a quadrilateral between each two samples of a bent one."""
    if not body.curved:
        return [_band(body, grow)]
    wide = _Curved(body.samples, body.r + grow,
                   [(d, r + grow) for d, r in body.profile] if body.profile else None)
    right, left = (wide.edge_points(side) for side in (-1, 1))
    return [[r0, r1, l1, l0] for (_, r0), (_, r1), (_, l0), (_, l1)
            in zip(right, right[1:], left, left[1:])]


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


def _stay_view(frame: Frame, tube: str, tag: str, top: _Top | None = None) -> View:
    """The true-length view of the stay `tube`: a straight stay in its own vertical plane
    (`_true_view`); a bent one as its developed strip (the straightened centre line, a tick
    at the start and end of each arc), with its bend-plane views below it."""
    t = next(t for t in frame.tubes if t.name == tube)
    name = f"{tube.removesuffix('_l')}_true"
    if not t.bends and not t.wrap_radius:
        return View(name, break_dim_lines(_true_items(frame, tube, tag, top)))
    strip = _true_items(frame, tube, tag, top, developed=True)
    strip.append(_arc_ticks(frame, t, tag))
    floor = bbox(strip)[1]
    blocks = _bend_plane_blocks(frame, t, tag)
    if t.wrap_radius:
        blocks += _wrap_blocks(frame, t, tag)
    for block in blocks:
        _, ymin, _, ymax = bbox(block)
        strip += [translate(i, 0.0, floor - STRIP_GAP - ymax) for i in block]
        floor -= STRIP_GAP + ymax - ymin
    return View(name, break_dim_lines(strip))


def _arc_ticks(frame: Frame, t, tag: str) -> Marked:
    """A tick across the developed strip at the start and the end of each arc."""
    body = _stay_body(frame, t, (0.0, 0.0), (frame.numbers[f"tube_length:{t.name}"], 0.0),
                      curved=False)
    marks = sorted({round(x, 9) for row in bend_rows(frame) if row.tube == t.name
                    for x in (row.arc_start, row.arc_end) if x is not None})
    return Marked(f"Dim{tag}Ticks",
                  [Line((x, -(body.r_at(x) + TICK_PAST)), (x, body.r_at(x) + TICK_PAST), "dim")
                   for x in marks])


def _bend_plane_blocks(frame: Frame, t, tag: str) -> list[list]:
    """The bend-plane views of the bent stay `t`, one for each plane its bends are in: the
    curve in that plane, x along the chord from the dropout node and y across it, the chord
    as a reference; each bend of the plane with its position along the chord and its offset
    dimensioned (below and left of the curve, STACK_STEP apart) and its radius and turn
    stated in one label beside its bend point, away from the chord (labels on one side stacked
    STACK_STEP apart). A bend in another plane is not true in this one, so it is only
    drawn. A stay with bends in one plane has one view."""
    from sabcad.tapers import outline_profile, radii_along
    a, b = frame.nodes[t.end], frame.nodes[t.start]
    path = path_of(frame.nodes, t)
    scaled = None
    if t.wrap_radius:  # the stay to the corner of its join, where its last leg ends
        wrap = tube_wrap(frame.nodes, t)
        path, b = wrap.stay, wrap.corner
        scaled = radii_along(frame, t, 0.0, path.length)
    elif (profile := outline_profile(frame, t)) is not None:
        scaled = [(f * path.length, od / 2) for f, od in profile]
    chord = math.dist(a, b)
    axis = tuple((q - p) / chord for p, q in zip(a, b))
    out, up = bend_axes(a, b, side=1)  # the left stay
    rows = {r.point: r for r in bend_rows(frame) if r.tube == t.name}
    bends = list(enumerate(sorted(t.bends, key=lambda k: k.pos), 1))
    planes = sorted({k.plane for _, k in bends})
    blocks = []
    for i, plane in enumerate(planes):
        suffix = "" if len(planes) == 1 else str(i + 1)
        phi = math.radians(plane)
        across = tuple(math.cos(phi) * o + math.sin(phi) * u for o, u in zip(out, up))

        def project(v):
            return (sum(x * c for x, c in zip(v, axis)), sum(x * c for x, c in zip(v, across)))

        origin = project(a)
        body = _Curved.of(path, project, t.od / 2, scaled, origin=origin).reversed()
        pts = [p for side in (1, -1) for _, p in body.edge_points(side)]
        ymin, ymax = min(0.0, *(y for _, y in pts)), max(0.0, *(y for _, y in pts))
        block = [Marked(f"Centre{tag}Bend{suffix}", body.centre_items()),
                 Marked(f"Centre{tag}BendChord{suffix}",
                        [Line((0.0, 0.0), (chord, 0.0), "centre")]),
                 Marked(f"Outline{tag}Bend{suffix}", _outline(body)),
                 Marked(f"Note{tag}Plane{suffix}",
                        [Text((0.0, ymax + BEND_DIM_GAP / 2), f"Plane {plane:.0f}°")])]
        here = [(k, bend) for k, bend in bends if bend.plane == plane]
        for j, (k, bend) in enumerate(here):
            line = ymin - BEND_DIM_GAP - j * BEND_STACK
            block.append(Marked(f"Dim{tag}BendPos{k}", linear_dim(
                (0.0, 0.0), (bend.pos, 0.0), line, mm_label(bend.pos), direction=(1, 0),
                gap=TRUE_LABEL_GAP)))
            block.append(Marked(f"Dim{tag}BendOffset{k}", linear_dim(
                (0.0, 0.0), (bend.pos, bend.offset), BEND_DIM_GAP + j * BEND_STACK,
                mm_label(bend.offset), direction=(0, 1), gap=TRUE_LABEL_GAP)))
        block = _clear_offset_labels(block, f"Dim{tag}BendOffset")
        legend = []
        for k, bend in here:
            row = rows[k]
            turn = "straight on" if row.turn is None else f"turn {row.turn:.1f}°"
            at, anchor = _bend_label_place(block, legend, bend, here, f"R{row.radius:.1f}mm, {turn}")
            legend.append(Text(at, f"R{row.radius:.1f}mm, {turn}", anchor=anchor))
        block.append(Marked(f"Note{tag}Bend{suffix}", legend))
        blocks.append(block)
    return blocks


def _clear_offset_labels(block: list, prefix: str) -> list:
    """`block` with the extension lines of its offset dimensions (groups `prefix`<k>) broken
    around every offset label as that label is enlarged on screen (BEND_LABEL_SIZE, FR-28): the
    stacked dimensions' extension lines run past the inner labels, which are longer than their
    spans once enlarged (FR-18 breaks them around the label at true size only)."""
    offsets = [m for m in block if isinstance(m, Marked) and m.tag.startswith(prefix)]
    labels = [replace(t, size=BEND_LABEL_SIZE) for m in offsets for t in _texts([m])]
    out = []
    for m in block:
        if m in offsets:
            items = []
            for it in m.items:
                horizontal = isinstance(it, Line) and abs(it.a[1] - it.b[1]) < 1e-9
                items += _broken_line(it, labels) if horizontal else [it]
            m = replace(m, items=items)
        out.append(m)
    return out


def _pieces(items) -> list[tuple[Point, Point]]:
    """The straight pieces of the lines, polylines and arcs of `items`."""
    out = []
    for it in items:
        if isinstance(it, Marked):
            out += _pieces(it.items)
        elif isinstance(it, Line):
            out.append((it.a, it.b))
        elif isinstance(it, Polyline):
            out += list(zip(it.points, it.points[1:]))
        elif isinstance(it, Arc):
            pts = arc_points(it.centre, it.r, it.start_deg, it.end_deg)
            out += list(zip(pts, pts[1:]))
        elif isinstance(it, Circle):
            pts = arc_points(it.centre, it.r, 0, 360)
            out += list(zip(pts, pts[1:]))
    return out


def _texts(items) -> list[Text]:
    return [t for it in items for t in (_texts(it.items) if isinstance(it, Marked) else
                                        [it] if isinstance(it, Text) else [])]


def _bend_label_place(block: list, placed: list[Text], bend, bends: list, text: str):
    """Where the label `text` of `bend` goes in the bend-plane view `block`: the point
    nearest the bend point, within 40 mm of the bend's position along the chord, starting
    there or ending there, where the label enlarged to 9 px at 0.49 px per mm (BEND_LABEL_SIZE) keeps
    BEND_LABEL_CLEAR from every line of the view, and is clear of every label of it (the
    heading, the dimensions', the labels `placed`), and is nearer this bend's point than that
    of any other bend of the plane. Returns (at, anchor)."""
    lines = _pieces(block)
    boxes = [text_box(replace(t, size=max(t.size, BEND_LABEL_SIZE)))
             for t in [*_texts(block), *placed]]
    mine = (bend.pos, bend.offset)
    others = [(b.pos, b.offset) for _, b in bends if b is not bend]
    low = min(y for a, b in lines for y in (a[1], b[1]))
    high = max(y for a, b in lines for y in (a[1], b[1]))
    best = None
    for anchor, dx in ((a, d) for a in ("start", "end") for d in range(0, 41, 4)):
        for y in (low + 2.0 * i for i in range(-60, int((high - low) / 2.0) + 61)):
            at = (bend.pos + dx if anchor == "start" else bend.pos - dx, y)
            d = math.dist(at, mine)
            if (best is not None and d >= best[0]) or any(d >= math.dist(at, o) for o in others):
                continue
            box = text_box(Text(at, text, BEND_LABEL_SIZE, anchor))
            x0, x1 = min(p[0] for p in box), max(p[0] for p in box)
            y0, y1 = min(p[1] for p in box), max(p[1] for p in box)
            grown = [(x0 - BEND_LABEL_CLEAR, y0 - BEND_LABEL_CLEAR),
                     (x1 + BEND_LABEL_CLEAR, y0 - BEND_LABEL_CLEAR),
                     (x1 + BEND_LABEL_CLEAR, y1 + BEND_LABEL_CLEAR),
                     (x0 - BEND_LABEL_CLEAR, y1 + BEND_LABEL_CLEAR)]
            if (all(_apart(grown, other) for other in boxes) and all(
                    _apart(grown, [a, b]) for a, b in lines
                    if max(a[0], b[0]) >= x0 - BEND_LABEL_CLEAR
                    and min(a[0], b[0]) <= x1 + BEND_LABEL_CLEAR)):
                best = (d, at, anchor)
    if best is None:
        raise ValueError("no room found beside a bend for its label")
    return best[1], best[2]


def _wrap_blocks(frame: Frame, t, tag: str) -> list[list]:
    """The views of a wrap-around seat stay's own arcs (sabcad.wrap), each in the plane of
    its arc, true shape: the join (the stay's last straight leg, the join arc, and the ring's
    tangent going on from it, in the plane of the leg and the forward direction), and the ring
    (seen down the seat tube's axis, front to the right, the rider's left up, with its
    diameter dimensioned). Each states its radius and turn, those of the bend table."""
    wrap = tube_wrap(frame.nodes, t)
    rows = {r.point: r for r in bend_rows(frame) if r.tube == t.name}
    blocks = []
    if wrap.left_join is not None:
        blocks.append(_join_block(frame, t, tag, wrap, rows["Join 1"]))
    blocks.append(_ring_block(frame, t, tag, wrap, rows["Ring"]))
    return blocks


def _dot3(u, v) -> float:
    return sum(a * b for a, b in zip(u, v))


def _view_block(tag: str, name: str, body, heading: str, legend: str, extra: list) -> list:
    """The items of one view of a wrap's arcs: its centre line and outline, its heading above
    and its legend of radius and turn below, and `extra` (dimensions)."""
    pts = [p for side in (1, -1) for _, p in body.edge_points(side)]
    ymin, ymax = min(y for _, y in pts), max(y for _, y in pts)
    return [Marked(f"Centre{tag}{name}", body.centre_items()),
            Marked(f"Outline{tag}{name}", _outline(body)),
            Marked(f"Note{tag}{name}Plane", [Text((0.0, ymax + BEND_DIM_GAP / 2), heading)]),
            *extra,
            Marked(f"Note{tag}{name}", [Text((0.0, ymin - 2 * BEND_DIM_GAP), legend)])]


def _join_block(frame: Frame, t, tag: str, wrap, row) -> list:
    """The join's view: x along the stay's last leg, y toward the ring."""
    from sabcad.tapers import radii_along
    join, leg = wrap.left_join, wrap.stay.end_tangent
    before = min(JOIN_STUB, max(0.0, wrap.last_leg - wrap.tangent))  # straight leg shown
    pieces = [LinePiece(tuple(p - before * d for p, d in zip(join.start, leg)), join.start,
                        before)] if before > 1e-9 else []
    tail = tuple(p + JOIN_STUB * d for p, d in zip(join.end, wrap.forward))
    path = CentrePath((*pieces, join, LinePiece(join.end, tail, JOIN_STUB)))

    def project(v):
        return (_dot3(v, leg), _dot3(v, join.inward))

    begin = wrap.left_length - join.length - before
    profile = radii_along(frame, t, begin, path.length)
    body = _Curved.of(path, project, t.od / 2, profile,
                      origin=project(path.point_at(0.0))).reversed()
    return _view_block(tag, "Join", body, "Join plane",
                       f"Join: R{row.radius:.1f}mm, turn {row.turn:.1f}°", [])


def _ring_block(frame: Frame, t, tag: str, wrap, row) -> list:
    """The ring's view, looking down the seat tube: x forward from the axis, y toward the
    rider's left; the stays leave the ring at its two ends, out of this plane, so only the
    ring is shown, with its diameter, the stays' spacing at the top."""
    def project(v):
        return (_dot3(v, wrap.forward), v[1])

    body = _Curved.of(CentrePath((wrap.ring,)), project, t.od / 2, None,
                      origin=project(wrap.centre)).reversed()
    span = 2 * wrap.radius
    dim = Marked(f"Dim{tag}RingSpan", linear_dim(
        (0.0, -span / 2), (0.0, span / 2), BEND_DIM_GAP, mm_label(span), direction=(0, 1),
        gap=TRUE_LABEL_GAP))
    return _view_block(tag, "Ring", body, "Ring plane (seen down the seat tube)",
                       f"Ring: R{row.radius:.1f}mm, turn {row.turn:.1f}°", [dim])


def _true_view(frame: Frame, tube: str, tag: str, top: _Top | None = None) -> View:
    """The stay `tube` in its own vertical plane (see `_true_items`)."""
    return View(f"{tube.removesuffix('_l')}_true",
                break_dim_lines(_true_items(frame, tube, tag, top)))


def _true_items(frame: Frame, tube: str, tag: str, top: _Top | None = None,
                developed: bool = False) -> list:
    """The items of the stay `tube` in its own vertical plane. With `top`, the seat stay's top
    end as built, its length to tip and cap angle (FR-5a); without, both ends left open.
    `developed`: the stay straightened to its developed length along the x axis (a bent
    stay's strip), without the angle to horizontal; the groups are named ...Developed."""
    n = frame.nodes
    t = next(t for t in frame.tubes if t.name == tube)
    kind = "Developed" if developed else "True"
    other3, rear3 = n[t.start], n[t.end]  # stays run from the front end to the dropout
    if developed:
        rear, other = (0.0, 0.0), (frame.numbers[f"tube_length:{tube}"], 0.0)
        horizontal = other[0]
    else:
        horizontal = math.hypot(other3[0] - rear3[0], other3[1] - rear3[1])
        rear, other = (0.0, rear3[2]), (horizontal, other3[2])
    body = _stay_body(frame, t, rear, other, curved=False)  # its normal n points up
    length = body.length

    # The angle to horizontal is drawn at the dropout end: a horizontal ray forward and an
    # arc to the stay. The length dimensions go on the stay's other side, and the angle
    # label on the ray's side away from the stay (above it for a falling or flat stay).
    rises = other[1] > rear[1]
    angle = math.degrees(math.atan2(abs(other[1] - rear[1]), horizontal))
    side = 1.0 if rises else -1.0  # length dimensions: left of rear->other if rising
    if developed:
        # A strip is flat: its dimensions go above it, so the labels (enlarged on screen,
        # FR-28, about their baselines) grow away from the strip and its arc ticks, which
        # reach TICK_PAST past its edges, not into them.
        side = 1.0
    # A dimension below a falling stay has its label growing toward the stay: room for it.
    reach = TRUE_OFFSET if side > 0 else LABEL_ROOM
    if top is not None and top.cap is not None and side > 0 and developed:
        reach = max(reach, _cap_height(body, top.cap) + 6.0)  # past the cap angle's rays
    offset = side * (body.r + reach)
    if top is None:
        outline = _outline(body)
        lengths = [Marked(f"Dim{tag}{kind}", linear_dim(rear, other, offset, mm_label(length),
                                                   gap=TRUE_LABEL_GAP))]
    else:
        outline = _top_end(body, top.cap or 0.0)
        lengths = _stay_lengths(body, top, offset, tag, kind)
    items: list = [Marked(f"Centre{tag}{kind}", [Line(rear, other, "centre")]),
                   Marked(f"Outline{tag}{kind}", outline),
                   Marked(f"Axle{tag}{kind}", axle_mark(rear)),
                   *lengths]
    if developed:
        if top is not None and top.cap is not None:
            items.append(Marked(f"Dim{tag}CapAngle", _cap_angle(body, side, top.cap)))
        return items

    angle_items: list = []
    if angle > ZERO_ANGLE:
        start, end = (0.0, angle) if rises else (-angle, 0.0)
        angle_items += [Line(rear, (rear[0] + ANGLE_RADIUS + RAY_PAST, rear[1]), "dim"),
                        Arc(rear, ANGLE_RADIUS, start, end, "dim")]
    if rises:  # below the ray, its label growing up toward it when enlarged: room for that
        angle_items.append(label_at((ANGLE_RADIUS, rear[1]), (0, -1), deg_label(angle),
                                    gap=LABEL_ROOM))
    else:  # clear of the stay's upper edge, which is on the ray when the stay is flat
        angle_items.append(label_at((ANGLE_RADIUS, rear[1] + body.r), (0, 1), deg_label(angle)))
    items.append(Marked(f"Dim{tag}Angle", angle_items))
    if top is not None and top.cap is not None:
        items.append(Marked(f"Dim{tag}CapAngle", _cap_angle(body, -side, top.cap)))
    return items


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


def _stay_lengths(body: _Body, top: _Top, offset: float, tag: str, kind: str = "True") -> list:
    """The stay's centre-to-centre length and its length to tip (FR-5a), both measured
    along the stay from its dropout end: the first `offset` from the stay, the second
    LABEL_ROOM further out, or the other way round when the tip is the shorter, so that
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
    lengths = [(mm_label(body.length), body.b, f"Dim{tag}{kind}"),
               ("TIP " + mm_label(top.tip), tip_point, f"Dim{tag}Tip")]
    if top.tip < body.length - 1e-9:
        lengths.reverse()
    step = math.copysign(LABEL_ROOM, offset)  # the inner label grows toward the outer line
    return [Marked(name, linear_dim(rear, end, offset + i * step, label, direction=body.u,
                                  gap=TRUE_LABEL_GAP))
            for i, (label, end, name) in enumerate(lengths)]


def _cap_height(body: _Body, cap: float) -> float:
    """How far from the stay's centre line the cap angle's rays reach: along the cap, RAY_PAST
    beyond the arc, CAP_REACH beyond where the cap meets the stay's edge."""
    return body.r_at(body.length) / math.cos(math.radians(cap)) + CAP_REACH + RAY_PAST


def _cap_angle(body: _Body, away: float, cap: float) -> list:
    """The cap angle `cap`, measured from square (FR-5a, FR-18), on the stay's `away` side
    (+1: +n): a line square to the stay and the cap line, each from just beyond the outline
    (EXT_GAP) to RAY_PAST beyond the arc; the arc on the top node between them, CAP_REACH
    beyond where the cap meets the stay's edge; and the label to the right of all of it,
    start-anchored on a baseline through the node, so that a label enlarged on screen
    (FR-28) grows away from the lines, not into them. At 0° the two lines are one and there
    is no arc."""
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
    points = [p for item in items for p in item_points(item)]
    k = abs(r * math.tan(math.radians(cap)))  # the cap's corners reach this far along the stay
    if abs(body.u[1]) < 1e-9:
        # A flat stay (a developed strip): the label sits just above its edge (clear of the
        # arc ticks), end-anchored to the left of the rays and of the tip's extension line,
        # so that enlarged on screen it grows left and up into free space (and stays inside
        # the view).
        left = min(min(p[0] for p in points), node[0] - k, node[0] - r)
        at = (left - TRUE_LABEL_GAP, node[1] + away * (r + TICK_PAST + 5.0))
    else:
        # A tilted stay: the label hangs below the lines (the cap angle is on the stay's lower
        # side), LABEL_ROOM under the lowest, end-anchored under their right end, so that
        # enlarged it grows left and up, away from them and inside the view.
        at = (max(max(p[0] for p in points), node[0] + r), min(p[1] for p in points) - LABEL_ROOM)
    items.append(Text(at, deg_label(cap), anchor="end"))
    return items

