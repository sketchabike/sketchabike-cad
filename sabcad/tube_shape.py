# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Tube centre lines with bend points (pure geometry, no engine).

A tube's centre line runs from `a` (the dropout end) to `b` as straight legs joined by
tangent arcs. Up to two bend points sit at `pos` mm from `a` along the chord, displaced by
`offset` mm in the direction `cos(plane) out + sin(plane) up` (`out` and `up` are unit
vectors perpendicular to the chord). The path is the polyline a, P1, P2, b; each interior
vertex becomes an arc of its `radius`, with tangent length `radius tan(turn / 2)`. A bend with
offset 0 is absent, so a tube without bends is the single chord.
"""

import math
from dataclasses import dataclass

from sabcad.model import Vec3

EPS = 1e-9


@dataclass(frozen=True)
class Bend:
    pos: float      # mm from the dropout end, along the chord
    offset: float   # mm; 0 means no bend
    plane: float    # degrees; 0 along `out`, 90 along `up`
    radius: float   # mm


def _sub(p, q):
    return (p[0] - q[0], p[1] - q[1], p[2] - q[2])


def _add(p, q):
    return (p[0] + q[0], p[1] + q[1], p[2] + q[2])


def _mul(v, k):
    return (v[0] * k, v[1] * k, v[2] * k)


def _dot(u, v):
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _unit(v):
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n)


@dataclass(frozen=True)
class Line:
    start: Vec3
    end: Vec3
    length: float

    def point_at(self, s: float) -> Vec3:
        return _add(self.start, _mul(self.tangent_at(s), s))

    def tangent_at(self, s: float) -> Vec3:
        return _unit(_sub(self.end, self.start))


@dataclass(frozen=True)
class Arc:
    centre: Vec3
    start: Vec3
    end: Vec3
    radius: float
    angle: float        # turn in radians
    start_dir: Vec3     # unit tangent at `start`
    inward: Vec3        # unit vector from `start` to the centre (perpendicular to `start_dir`)

    @property
    def length(self) -> float:
        return self.radius * self.angle

    def point_at(self, s: float) -> Vec3:
        phi = s / self.radius
        return _add(self.centre, _add(_mul(self.inward, -self.radius * math.cos(phi)),
                                      _mul(self.start_dir, self.radius * math.sin(phi))))

    def tangent_at(self, s: float) -> Vec3:
        phi = s / self.radius
        return _add(_mul(self.inward, math.sin(phi)), _mul(self.start_dir, math.cos(phi)))


@dataclass(frozen=True)
class Path:
    pieces: tuple

    @property
    def length(self) -> float:
        return sum(p.length for p in self.pieces)

    @property
    def start_tangent(self) -> Vec3:
        return self.pieces[0].tangent_at(0.0)

    @property
    def end_tangent(self) -> Vec3:
        return self.pieces[-1].tangent_at(self.pieces[-1].length)

    def _locate(self, s: float):
        s = min(max(s, 0.0), self.length)
        for piece in self.pieces[:-1]:
            if s <= piece.length:
                return piece, s
            s -= piece.length
        return self.pieces[-1], min(s, self.pieces[-1].length)

    def point_at(self, s: float) -> Vec3:
        piece, local = self._locate(s)
        return piece.point_at(local)

    def tangent_at(self, s: float) -> Vec3:
        piece, local = self._locate(s)
        return piece.tangent_at(local)


def _line(start: Vec3, end: Vec3) -> Line:
    return Line(start, end, math.dist(start, end))


def centre_line(a: Vec3, b: Vec3, bends: list[Bend], out: Vec3, up: Vec3) -> Path:
    """The path from `a` (dropout end) to `b`; ValueError if its arcs do not fit."""
    chord = math.dist(a, b)
    axis = _unit(_sub(b, a))
    active = sorted((k for k in bends if k.offset != 0), key=lambda k: k.pos)
    if not active:
        return Path((Line(a, b, chord),))
    verts = [a]
    for k in active:
        if not 0 < k.pos < chord:
            raise ValueError(f"Bend position {k.pos:g} mm is not inside the {chord:g} mm chord.")
        if k.radius <= 0:
            raise ValueError(f"Bend radius {k.radius:g} mm must be positive.")
        phi = math.radians(k.plane)
        side = _add(_mul(out, math.cos(phi)), _mul(up, math.sin(phi)))
        verts.append(_add(_add(a, _mul(axis, k.pos)), _mul(side, k.offset)))
    verts.append(b)
    dirs = [_unit(_sub(q, p)) for p, q in zip(verts, verts[1:])]
    legs = [math.dist(p, q) for p, q in zip(verts, verts[1:])]
    turns = [math.acos(max(-1.0, min(1.0, _dot(d1, d2)))) for d1, d2 in zip(dirs, dirs[1:])]
    tangents = [k.radius * math.tan(th / 2) for k, th in zip(active, turns)]
    for i in range(len(tangents) - 1):
        if tangents[i] + tangents[i + 1] > legs[i + 1] + EPS:
            raise ValueError(f"Bend arcs overlap: tangent lengths {tangents[i]:.1f} and "
                             f"{tangents[i + 1]:.1f} mm exceed the {legs[i + 1]:.1f} mm between them.")
    for i, t in enumerate(tangents):
        for leg in (legs[i], legs[i + 1]):
            if t > leg + EPS:
                raise ValueError(f"Bend {i + 1} tangent length {t:.1f} mm is longer than its "
                                 f"{leg:.1f} mm leg.")
    pieces = []
    cursor = a
    for i, (k, th, t) in enumerate(zip(active, turns, tangents)):
        d1, d2, v = dirs[i], dirs[i + 1], verts[i + 1]
        if th < EPS:
            continue  # collinear: no arc
        start, end = _sub(v, _mul(d1, t)), _add(v, _mul(d2, t))
        inward = _unit(_sub(d2, _mul(d1, _dot(d1, d2))))
        if math.dist(cursor, start) >= EPS:  # arcs that touch have no line between them
            pieces.append(_line(cursor, start))
        pieces.append(Arc(_add(start, _mul(inward, k.radius)), start, end, k.radius, th, d1, inward))
        cursor = end
    if math.dist(cursor, b) >= EPS:
        pieces.append(_line(cursor, b))
    return Path(tuple(pieces))
