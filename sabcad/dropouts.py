# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Dropout plates, one definition for page 3 and the 3D model (PRD FR-11).

One plate per side at each axle, centered on the axle in x and z, `dropout_thickness`
thick along y. The plates' inner faces sit at y = +-O.L.D./2 (`rear_old` at the rear,
`front_old` at the front), so the gap between them is the O.L.D.; each plate extends
outward by its thickness. The left plate is at +y; the right plate mirrors it.

The other styles are built here as convex pieces (hulls of circles) minus convex cut-outs in
the side plane (model x, z), with no PythonSCAD import. The tube ends, the tang radius and
the polygons are defined once, for the 3D model and the drawing.
"""

import math
from dataclasses import dataclass

from .convex import (EPS, Point, Segment, clip_interval, clip_outside, edges, hull,
                     point_at)
from .curves import leg_direction
from .model import Frame, Vec3

# The dropout style inputs' choices, in form order (PRD 5.2, FR-11). Each end's default is
# its first style; `plate` is the plate below, unchanged. `cut_to_fit` is a dropout the library
# does not hold: the tubes run to the axle as for `plate`, and no dropout is drawn or built.
CUT_TO_FIT = "cut_to_fit"
REAR_STYLES = ("vertical_hanger", "vertical", "track", "plate", CUT_TO_FIT)
FRONT_STYLES = ("vertical", "plate", CUT_TO_FIT)
PLATE = "plate"
CUT_NOTES = {"rear": "Stays are drawn center to center to the axle; cut them to fit the "
                     "dropout.",
             "front": "Fork blades are drawn to the axle; cut them to fit the dropout."}

PLATE_LENGTH = 40.0  # mm along x
PLATE_HEIGHT = 30.0  # mm along z


def plate_faces(old: float, thickness: float) -> tuple[float, float]:
    """(inner, outer) face y of the left plate."""
    return old / 2, old / 2 + thickness


def plate_mid(old: float, thickness: float) -> float:
    """y of the left plate's mid-plane, where a stay or fork blade end sits."""
    inner, outer = plate_faces(old, thickness)
    return (inner + outer) / 2


# The tang constants. Each [A] constant is assumed, a visualization-grade guess not checked on
# the bench (PRD FR-11, [A]); the others are the design's own choices.
HANGER_EYE = 25.0  # mm from the axle to the hanger eye; assumed (PRD FR-11, [A])
HANGER_DEG = -30.0  # the eye's direction from straight down, + forward; assumed (FR-11, [A])
HANGER_BOSS_R = 8.0  # mm; assumed (PRD FR-11, [A])
HANGER_HOLE_D = 10.0  # mm: M10 x 1.0, plain
SLOT_RUN = 100.0  # mm from the closed end, past all material
TANG_DISTANCE = {"chainstay": 35.0, "seat_stay": 30.0,
                 "fork_blade": 30.0}  # mm from the dropout node; assumed (PRD FR-11, [A])
TANG_OD_FRACTION = 0.35  # of the tube's OD; assumed (PRD FR-11, [A])
TANG_MIN_R = 2.0  # mm; assumed (PRD FR-11, [A])
HIDDEN_MARGIN = 0.2  # mm: the plate stays this far inside the stay (covers the 48-facet mesh)
DRAWING_TOLERANCE = 0.005  # mm: the drawing's arcs are within this of the circle

# The tubes that carry a tang at each end, in lobe order.
TANG_TUBES = {"rear": ("chainstay", "seat_stay"), "front": ("fork_blade",)}


@dataclass(frozen=True)
class Style:
    """One dropout style's constants (PRD FR-11 table). `slot_deg` is from straight down,
    + forward; `travel` is the slot's travel, with the axle at mid-travel."""

    slot_width: float
    slot_deg: float
    travel: float
    boss_r: float
    hanger: bool


# Keyed (end, style). The track travel, the front slot direction and the boss radii are
# assumed (PRD FR-11, [A]).
DROPOUT_STYLES = {
    ("rear", "vertical_hanger"): Style(10.0, 15.0, 0.0, 12.0, True),
    ("rear", "vertical"): Style(10.0, 15.0, 0.0, 12.0, False),
    ("rear", "track"): Style(10.0, -90.0, 20.0, 12.0, False),
    ("front", "vertical"): Style(9.0, 30.0, 0.0, 11.0, False),
}


@dataclass(frozen=True)
class Disc:
    center: Point
    r: float


Hull = tuple[Disc, ...]  # the convex hull of its discs


@dataclass(frozen=True)
class Shape:
    """A dropout plate's side view: the material is the union of `pieces` minus `cutouts`.
    Pieces: the body, a lobe per tube in TANG_TUBES order, then the hanger lobe. Cut-outs:
    the slot, then the eye hole."""

    pieces: tuple[Hull, ...]
    cutouts: tuple[Hull, ...]


def direction(deg: float) -> Point:
    """The unit direction at `deg` from straight down, + forward: (sin, -cos) in (x, z)."""
    a = math.radians(deg)
    return (math.sin(a), -math.cos(a))


def _tube(frame: Frame, name: str):
    for tube in frame.tubes:
        if tube.name == name:
            return tube
    raise ValueError(f"No tube {name!r} in the frame.")


def _tang_key(name: str) -> str:
    """'chainstay_l' -> 'chainstay'."""
    key = name.rsplit("_", 1)[0]
    if key not in TANG_DISTANCE:
        raise ValueError(f"No tang on tube {name!r}.")
    return key


def _axis(frame: Frame, name: str) -> tuple[Vec3, Vec3]:
    """The tube's dropout node, and the unit axis from it into the tube: toward its other
    node, or along its end leg when it bends (PRD FR-11)."""
    tube = _tube(frame, name)
    return frame.nodes[tube.end], leg_direction(frame.nodes, tube, at_dropout=True)


def tube_end(frame: Frame, tube: str) -> Vec3:
    """Where a stay or blade stops: its dropout node + d.u, d the tang distance and u the
    unit axis into the tube (the chord's direction, or the end leg's when it bends)."""
    d = TANG_DISTANCE[_tang_key(tube)]
    node, u = _axis(frame, tube)
    return tuple(n + d * c for n, c in zip(node, u))


def tang_length(frame: Frame, tube: str) -> float:
    """How far a stay or blade stops from its dropout node: the tang distance, along the
    tube (the same as the distance from the node to `tube_end`)."""
    return math.dist(frame.nodes[_tube(frame, tube).end], tube_end(frame, tube))


def has_tang(style: str) -> bool:
    """Whether a dropout style gives its stays or blades a tang: every library style does;
    `plate` and `cut_to_fit` end them at the node (PRD FR-11)."""
    return style not in (PLATE, CUT_TO_FIT)


def cut_notes(values: dict) -> tuple[str, ...]:
    """The notes for pages 2 and 3 (PRD FR-20): one for each end whose style is `cut_to_fit`,
    the rear's first. `()` when there is none."""
    return tuple(note for end, note in CUT_NOTES.items()
                 if values[f"{end}_dropout"] == CUT_TO_FIT)


def end_length(frame: Frame, tube: str, style: str) -> float:
    """How far from its dropout node the outline of the stay or blade `tube` ends in a
    drawing (PRD FR-18, FR-19): at its tang, or at the node itself for a style with no tang."""
    return tang_length(frame, tube) if has_tang(style) else 0.0


def hidden_limit(od: float, offset: float, thickness: float, k: float) -> float:
    """The largest tang radius whose plate section stays HIDDEN_MARGIN inside the stay, to
    first order: sqrt(R^2 - a^2/(1 - k^2)), R = od/2 - margin, a = offset + thickness/2,
    k = |u_y|. 0.0 when no radius fits, and never raises: when R <= 0 there is no room, and
    when k >= 1 - 1e-12 the axis lies in the plate's plane (float error included), so no
    radius can be hidden."""
    r = od / 2 - HIDDEN_MARGIN
    if r <= 0 or k >= 1 - 1e-12:
        return 0.0
    inside = r * r - (offset + thickness / 2) ** 2 / (1 - k * k)
    return math.sqrt(inside) if inside > 0 else 0.0


def tang_radius(frame: Frame, tube: str, *, old: float, thickness: float) -> float:
    """min(TANG_OD_FRACTION x OD, the hidden limit), at least TANG_MIN_R."""
    _, u = _axis(frame, tube)
    offset = abs(abs(tube_end(frame, tube)[1]) - plate_mid(old, thickness))
    from .tapers import od_at_node  # tapers imports this module

    t = _tube(frame, tube)
    od = od_at_node(frame, t, t.end)  # the OD where the tube stops, at its tang
    limit = hidden_limit(od, offset, thickness, abs(u[1]))
    return max(TANG_MIN_R, min(TANG_OD_FRACTION * od, limit))


def tang_circle(frame: Frame, tube: str, *, old: float, thickness: float) -> Disc:
    """The tang's disc in the side plane: centered on the side projection of `tube_end`."""
    end = tube_end(frame, tube)
    return Disc((end[0], end[2]), tang_radius(frame, tube, old=old, thickness=thickness))


def _style(end: str, style: str) -> Style:
    try:
        return DROPOUT_STYLES[(end, style)]
    except KeyError:
        raise ValueError(f"No dropout shape for end {end!r}, style {style!r}.") from None


def slot_segment(end: str, style: str, frame: Frame) -> tuple[Point, Point]:
    """The slot's closed-end center (the axle, moved travel/2 back along the slot), and that
    + SLOT_RUN along the slot."""
    s = _style(end, style)
    dx, dz = direction(s.slot_deg)
    ax, _, az = frame.nodes[f"{end}_axle"]
    closed = (ax - s.travel / 2 * dx, az - s.travel / 2 * dz)
    return closed, (closed[0] + SLOT_RUN * dx, closed[1] + SLOT_RUN * dz)


def dropout_shape(end: str, style: str, side: str, frame: Frame, *, old: float,
                  thickness: float) -> Shape:
    """The dropout's side view. The hanger is on the right plate of the rear only.
    ValueError for `plate` and for an unknown end, style or side."""
    s = _style(end, style)
    if side not in ("l", "r"):
        raise ValueError(f"Unknown side {side!r}.")
    closed, far = slot_segment(end, style, frame)
    dx, dz = direction(s.slot_deg)
    centers = [closed]
    if s.travel:
        centers.append((closed[0] + s.travel * dx, closed[1] + s.travel * dz))
    body = tuple(Disc(c, s.boss_r) for c in centers)
    pieces = [body]
    for key in TANG_TUBES[end]:
        pieces.append(body + (tang_circle(frame, f"{key}_{side}", old=old,
                                          thickness=thickness),))
    half = s.slot_width / 2
    cutouts = [(Disc(closed, half), Disc(far, half))]
    if s.hanger and side == "r":
        ex, ez = direction(HANGER_DEG)
        ax, _, az = frame.nodes[f"{end}_axle"]
        eye = (ax + HANGER_EYE * ex, az + HANGER_EYE * ez)
        pieces.append(body + (Disc(eye, HANGER_BOSS_R),))
        cutouts.append((Disc(eye, HANGER_HOLE_D / 2),))
    return Shape(tuple(pieces), tuple(cutouts))


def _polygon(discs: Hull, facets: int) -> list[Point]:
    points = [(d.center[0] + d.r * math.cos(2 * math.pi * i / facets),
               d.center[1] + d.r * math.sin(2 * math.pi * i / facets))
              for d in discs for i in range(facets)]
    return hull(points)


def shape_polygons(shape: Shape, facets: int) -> tuple[list[list[Point]], list[list[Point]]]:
    """(pieces, cut-outs) as convex counter-clockwise polygons. Disc vertex i is at angle
    360 i/facets from +x, inscribed as PythonSCAD's circles."""
    return ([_polygon(h, facets) for h in shape.pieces],
            [_polygon(h, facets) for h in shape.cutouts])


def drawing_facets(r: float) -> int:
    """The smallest multiple of 4 whose sagitta r(1 - cos(pi/n)) is at most
    DRAWING_TOLERANCE."""
    n = 4
    while r * (1 - math.cos(math.pi / n)) > DRAWING_TOLERANCE:
        n += 4
    return n


def _same(s: Segment, t: Segment) -> bool:
    """Equal, in either direction, within EPS."""
    return ((math.dist(s[0], t[0]) <= EPS and math.dist(s[1], t[1]) <= EPS)
            or (math.dist(s[0], t[1]) <= EPS and math.dist(s[1], t[0]) <= EPS))


def _unique(segments: list[Segment]) -> list[Segment]:
    """`segments` without the zero-length ones and the duplicates (equal, in either
    direction, within EPS), in first-seen order. Buckets of 1e-6 on the midpoint keep it
    linear."""
    kept: list[Segment] = []
    cells: dict[tuple[int, int], list[Segment]] = {}
    for seg in segments:
        if math.dist(*seg) < EPS:
            continue
        cx = round((seg[0][0] + seg[1][0]) / 2e-6)
        cy = round((seg[0][1] + seg[1][1]) / 2e-6)
        near = [t for i in (-1, 0, 1) for j in (-1, 0, 1) for t in cells.get((cx + i, cy + j), ())]
        if any(_same(seg, t) for t in near):
            continue
        cells.setdefault((cx, cy), []).append(seg)
        kept.append(seg)
    return kept


def _cutout_edge_parts(a: Point, b: Point, pieces: list[list[Point]],
                       others: list[list[Point]]) -> list[Segment]:
    """The parts of a cut-out edge inside the union of the pieces and outside the other
    cut-outs. The pieces' inside intervals are merged along the edge, so a part inside
    several pieces is one part."""
    spans = sorted(span for piece in pieces if (span := clip_interval(a, b, piece)))
    merged: list[list[float]] = []
    slack = EPS / math.dist(a, b)
    for t0, t1 in spans:
        if merged and t0 <= merged[-1][1] + slack:
            merged[-1][1] = max(merged[-1][1], t1)
        else:
            merged.append([t0, t1])
    parts = [(point_at(a, b, t0), point_at(a, b, t1)) for t0, t1 in merged]
    for other in others:
        parts = [q for p0, p1 in parts for q in clip_outside(p0, p1, other)]
    return parts


def outline_segments(pieces: list[list[Point]], cutouts: list[list[Point]]) -> list[Segment]:
    """The drawable outline of the union of the convex counter-clockwise `pieces` minus the
    convex `cutouts` (PRD FR-19, FR-22). A piece's edges are kept outside every other piece
    and every cut-out; a cut-out's edges are kept inside some piece and outside the other
    cut-outs. Duplicates and zero-length pieces are dropped."""
    out: list[Segment] = []
    for i, piece in enumerate(pieces):
        for a, b in edges(piece):
            parts = [(a, b)]
            for other in pieces[:i] + pieces[i + 1:] + cutouts:
                parts = [q for p0, p1 in parts for q in clip_outside(p0, p1, other)]
            out += parts
    for i, cutout in enumerate(cutouts):
        for a, b in edges(cutout):
            out += _cutout_edge_parts(a, b, pieces, cutouts[:i] + cutouts[i + 1:])
    return _unique(out)


def drawn_outline(frame: Frame, end: str, style: str, *, old: float, thickness: float
                  ) -> tuple[list[Segment], list[Disc]]:
    """The right plate of the dropout at `end` as the drawings show it, in the side plane
    (model x, z): its outline segments, unhidden, and its round holes (the hanger's eye, a
    circle so that no polygon edge meets it). `plate` is its PLATE_LENGTH x PLATE_HEIGHT
    rectangle centered on the axle, with no holes (PRD FR-11, FR-19)."""
    if style == PLATE:
        ax, _, az = frame.nodes[f"{end}_axle"]
        w, h = PLATE_LENGTH / 2, PLATE_HEIGHT / 2
        corners = [(ax - w, az - h), (ax + w, az - h), (ax + w, az + h), (ax - w, az + h)]
        return list(zip(corners, corners[1:] + corners[:1])), []
    shape = dropout_shape(end, style, "r", frame, old=old, thickness=thickness)
    facets = drawing_facets(max(d.r for hull in shape.pieces + shape.cutouts for d in hull))
    pieces, cutouts = shape_polygons(shape, facets)
    # The first cut-out is the slot; the others are the hanger's eye hole.
    return outline_segments(pieces, cutouts[:1]), [hole[0] for hole in shape.cutouts[1:]]


def tube_band(frame: Frame, tube: str, *, start: str) -> list[Point]:
    """The tube's side-plane outline, counter-clockwise, from `start` to the projected far
    node, as wide as the tube's OD there: a rectangle when straight, else its profile
    (sabcad.tapers): 4 points, or 6 when the taper ends along the tube. `"tang"` starts at
    the projected tube end, `"node"` at the projected dropout node (for `plate`). A tube
    whose projection has no length gives a square of side OD at the start. ValueError for
    any other `start`."""
    from .tapers import od_at  # tapers imports this module

    if start not in ("tang", "node"):
        raise ValueError(f"Unknown band start {start!r}.")
    t = _tube(frame, tube)
    node = tube_end(frame, tube) if start == "tang" else frame.nodes[t.end]
    far = frame.nodes[t.start]
    a, b = (node[0], node[2]), (far[0], far[2])
    length = math.dist(a, b)

    reach = math.dist(node, far)  # 3D; the projection is linear, so fractions carry over
    at_node = 0.0 if t.taper_node is None else math.dist(frame.nodes[t.taper_node], node)

    def od(f: float) -> float:
        """The OD a fraction f of the way from the start to the far node."""
        if t.taper_node is None:
            return t.od
        return od_at(t, at_node + f * reach if t.taper_node == t.end else (1 - f) * reach)

    if length <= EPS:
        dx, dz, b = 1.0, 0.0, (a[0] + od(0), a[1])
        widths = [(0.0, od(0)), (1.0, od(0))]
    else:
        dx, dz = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        fractions = [0.0, 1.0]
        if t.taper_node is not None and reach > EPS:
            # Where the profile stops tapering, when that is along the tube.
            f = (t.taper_length + t.taper_offset - at_node) / reach \
                if t.taper_node == t.end else 1 - t.taper_length / reach
            if EPS < f < 1 - EPS:
                fractions.insert(1, f)
        widths = [(f, od(f)) for f in fractions]
    rows = []
    for f, width in widths:
        w = width / 2
        c = (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))
        rows.append(((c[0] + dz * w, c[1] - dx * w), (c[0] - dz * w, c[1] + dx * w)))
    # `rows` hold (right-hand, left-hand) points; the outline runs along one side and back.
    return [r[0] for r in rows] + [r[1] for r in reversed(rows)]


SEAM_OVERLAP = 1e-3  # mm: how far the two pieces of a band reach across their seam


def _toward(p: Point, q: Point, k: float) -> Point:
    """The point k beyond p on the line from q through p."""
    d = math.dist(p, q)
    return (p[0] + k * (p[0] - q[0]) / d, p[1] + k * (p[1] - q[1]) / d)


def band_pieces(band: list[Point]) -> list[list[Point]]:
    """The convex counter-clockwise pieces of a `tube_band`: itself when it has 4 points,
    else (6 points: the taper, then the straight part) a quadrilateral for each, which are
    convex whether the tube narrows or flares. Each piece runs SEAM_OVERLAP past the chord
    where they meet, along its own edges, so that a segment lying on the chord is strictly
    inside one of them (a segment along a polygon's edge is not inside it)."""
    if len(band) == 4:
        return [band]
    r0, r1, r2, l2, l1, l0 = band
    k = SEAM_OVERLAP
    return [[r0, _toward(r1, r0, k), _toward(l1, l0, k), l0],
            [_toward(r1, r2, k), r2, l2, _toward(l1, l2, k)]]


def hidden_by(segments: list[Segment], covers: list[list[Point]]) -> list[Segment]:
    """The parts of `segments` outside every cover polygon."""
    for cover in covers:
        segments = [q for a, b in segments for q in clip_outside(a, b, cover)]
    return segments
