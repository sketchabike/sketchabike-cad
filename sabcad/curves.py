# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Bent tubes in a solved frame (PRD 5.2, 5.3): from the bend inputs to each tube's centre line.

A chainstay, seat stay or fork blade bends at up to two points, one input set for both sides,
mirrored. The centre line (`sabcad.tube_shape`) runs from the tube's dropout node (`Tube.end`)
to its far node (`Tube.start`); a bend's `pos` is measured from the dropout node. The tube
carries its bends in `Tube.bends` (those with a non-zero offset, in input order); its path is
`path_of`. Pure geometry: no engine.
"""

import math

from sabcad.model import Tube, Vec3
from sabcad.tube_shape import Bend, Path, centre_line

MIN_END = 20.0  # mm: a bend point is at least this far from either end of the chord (FR-5)
ARC_STEP = math.radians(1.0)  # an arc is a polyline of at most this turn per segment


class BendError(ValueError):
    """The bends do not fit their tube. `index` is the position, among the tube's active
    bends, of the one at fault; None when the bends together are."""

    def __init__(self, message: str, index: int | None = None):
        super().__init__(message)
        self.index = index


def base_of(name: str) -> str:
    """'chainstay_l' -> 'chainstay'; the names of the main tubes are their own."""
    return name[:-2] if name.endswith(("_l", "_r")) else name


def bend_names(base: str, k: int) -> tuple[str, str, str, str]:
    """The inputs of bend `k` (1 or 2) of the tube `base`: position, offset, plane, radius."""
    return tuple(f"{base}_bend{k}_{n}" for n in ("pos", "offset", "plane", "radius"))


def active(values: dict, base: str) -> list[tuple[int, Bend]]:
    """The bends of the tube `base` that exist, as (k, Bend): those with a non-zero offset."""
    bends = []
    for k in (1, 2):
        pos, offset, plane, radius = (values[n] for n in bend_names(base, k))
        if offset != 0:
            bends.append((k, Bend(pos, offset, plane, radius)))
    return bends


def bend_axes(a: Vec3, b: Vec3, *, side: int, rake: Vec3 | None = None) -> tuple[Vec3, Vec3]:
    """The unit vectors (out, up) of the bend planes 0 and 90 degrees for a tube from `a` (its
    dropout node) to `b`; `side` is +1 for the left tube (+y), -1 for the right.

    A stay (`rake` None): `out` is horizontal and perpendicular to the chord, pointing away
    from the centre plane (the left stay's points left); `up` is chord x out, turned to have a
    positive z.
    A fork blade (`rake` the unit direction perpendicular to the steering axis, forward): `up`
    is the part of `rake` perpendicular to the chord, so it points away from the steering axis
    in the fork's plane; `out` is perpendicular to the chord and `up`, away from the centre
    plane."""
    length = math.dist(a, b)
    c = tuple((q - p) / length for p, q in zip(a, b))
    if rake is None:
        h = math.hypot(c[0], c[1])
        out = (-c[1] / h, c[0] / h, 0.0)
        if out[1] * side < 0:
            out = (-out[0], -out[1], 0.0)
        up = _cross(c, out)
        if up[2] < 0:
            up = (-up[0], -up[1], -up[2])
        return out, up
    along = sum(r * k for r, k in zip(rake, c))
    perp = tuple(r - along * k for r, k in zip(rake, c))
    n = math.sqrt(sum(x * x for x in perp))
    up = tuple(x / n for x in perp)
    out = _cross(c, up)
    if out[1] * side < 0:
        out = (-out[0], -out[1], -out[2])
    return out, up


def _cross(u: Vec3, v: Vec3) -> Vec3:
    return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])


def path_of(nodes: dict, tube: Tube) -> Path:
    """The tube's centre line, from its dropout node (`tube.end`) to its far node
    (`tube.start`). BendError if its bends do not fit. A wrap-around seat stay (`wrap_radius`)
    is one tube, so its path is the whole wrap, from its dropout node to the other one
    (sabcad.wrap.tube_path); WrapError if the wrap does not fit."""
    if tube.wrap_radius:
        from sabcad.wrap import tube_path  # wrap uses this module
        return tube_path(nodes, tube)
    a, b = nodes[tube.end], nodes[tube.start]
    if not tube.bends:
        return centre_line(a, b, [], (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    chord = math.dist(a, b)
    for i, bend in enumerate(tube.bends):
        if bend.pos > chord - MIN_END + 1e-9:
            raise BendError(f"position {bend.pos:g} mm is less than {MIN_END:g} mm short of "
                            f"the far end of the {chord:.1f} mm chord", i)
    side = 1 if tube.name.endswith("_l") else -1
    rake = _rake(nodes) if base_of(tube.name) == "fork_blade" else None
    out, up = bend_axes(a, b, side=side, rake=rake)
    try:
        return centre_line(a, b, list(tube.bends), out, up)
    except ValueError as err:
        raise BendError(str(err).removesuffix(".")) from None


def leg_direction(nodes: dict, tube: Tube, *, at_dropout: bool) -> Vec3:
    """The unit direction of the tube's end leg at one end, pointing into the tube: at its
    dropout node (`tube.end`) when `at_dropout`, else at its far node (`tube.start`). The
    tube's chord when it is straight. An end feature of a bent tube (the tang, the cap or
    butt plane, the joint on the BB shell) follows this direction, not the chord's: they
    differ by about atan(offset / leg length). BendError if the tube's bends do not fit."""
    a, b = nodes[tube.end], nodes[tube.start]
    if not tube.bends and not tube.wrap_radius:
        near, far = (a, b) if at_dropout else (b, a)
        length = math.dist(near, far)
        return tuple((f - n) / length for n, f in zip(near, far))
    path = path_of(nodes, tube)
    return path.start_tangent if at_dropout else tuple(-t for t in path.end_tangent)


def _rake(nodes: dict) -> Vec3:
    """The unit direction perpendicular to the steering axis in the side plane, pointing
    forward: the direction a fork's rake is measured in."""
    bottom, top = nodes["crown_race"], nodes["head_tube_top"]
    length = math.dist(bottom, top)
    ax, az = (top[0] - bottom[0]) / length, (top[2] - bottom[2]) / length
    return (az, 0.0, -ax)  # the axis points up and back; this is forward and up


def arc_middles(path: Path) -> list[float]:
    """The developed distance from the path's start to the middle of each arc, in order."""
    middles, s = [], 0.0
    for piece in path.pieces:
        if hasattr(piece, "angle"):
            middles.append(s + piece.length / 2)
        s += piece.length
    return middles


def polyline(path: Path) -> list[tuple[float, Vec3]]:
    """(distance from the path's start, point) along the path: each leg's ends and every arc
    cut into steps of at most ARC_STEP of turn, so an arc is off its chords by under 1e-4 of
    its radius."""
    points = [(0.0, path.pieces[0].point_at(0.0))]
    s = 0.0
    for piece in path.pieces:
        steps = math.ceil(piece.angle / ARC_STEP) if hasattr(piece, "angle") else 1
        for i in range(1, steps + 1):
            local = piece.length * i / steps
            points.append((s + local, piece.point_at(local)))
        s += piece.length
    return points
