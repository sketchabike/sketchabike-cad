# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Wrap-around seat stays (PRD 5.2, FR-5a): the two stays are one continuous tube. Each stay
runs up from its dropout end, turns by a tangent join arc, and the tube goes on as a
semicircular ring round the front of the seat tube, to the other stay. Pure geometry: no engine.

The ring is the exact semicircle of radius s / 2 (s = `ss_spacing_top`) about the seat tube's
axis, in the plane square to the axis through the stays' top nodes L, from the left node
through the front to the right one. Each join is a planar arc of radius `ss_wrap_radius`
that ends at L, tangent there to the ring's forward direction. Its corner is V = L - t
forward, where t = rho tan(theta / 2) and theta is the turn from the stay's last straight leg
into `forward`. That leg runs to V, not to L, so its direction depends on t: the corner is found
by iterating (it converges fast; the turn changes by about t / leg length per step). Seat stay
bends (sabcad.curves) lie below the join, on the stay from the dropout end to V. The path is
G1 throughout, from the left dropout end to the right one.
"""

import math
from dataclasses import dataclass

from .curves import active, bend_names, path_of
from .model import Tube, Vec3
from .tube_shape import Arc, Line, Path

EPS = 1e-9
_MAX_TURNS = 200  # iterations to find the corner; each gains a factor well under 1/2


class WrapError(ValueError):
    """The wrap does not fit; `params` names the inputs at fault (FR-5)."""

    def __init__(self, message: str, params: tuple[str, ...]):
        super().__init__(message)
        self.params = params


@dataclass(frozen=True)
class Wrap:
    """A solved wrap: `path` runs from the left dropout end to the right one, in this order:
    the left stay (its bends and straight legs, ending at the join's start), the left join
    arc, the ring, the right join arc, the right stay. A join is None when the stay already
    points along `forward` (no turn)."""

    path: Path
    stay: Path          # the left stay's center line, from its dropout end to the corner V
    left_join: Arc | None
    ring: Arc           # one arc of pi about `axis`, from the left node to the right one
    right_join: Arc | None
    corner: Vec3        # V of the left stay (the right one's is its mirror)
    tangent: float      # t = rho tan(theta / 2), mm
    turn: float         # theta, radians
    center: Vec3        # the ring's center, on the seat tube's axis
    axis: Vec3          # unit direction of the seat tube's axis, up the tube
    forward: Vec3       # unit direction square to the axis, in the side plane, toward the front
    radius: float       # the ring's radius, s / 2, mm
    left_length: float  # developed length from the left dropout end to the left node L
    last_leg: float     # length of the straight leg that ends at V (0 if an arc ends there)


def length_inputs(values: dict) -> tuple[str, ...]:
    """The inputs that set where the wrap's join falls: what a refusal that it does not fit
    names, after the style input."""
    bends = tuple(n for k, _ in active(values, "seat_stay") for n in bend_names("seat_stay", k))
    return ("ss_top_style", "ss_wrap_radius", "layout", "seat_angle", "chainstay_length",
            "bb_drop", "seat_stay_offset", "seat_tube_length", "seat_tube_extension",
            "ss_spacing_dropout", "ss_overlap", "seat_tube_od", "seat_stay_od", *bends)


def wrap_path(nodes: dict, values: dict) -> Path:
    """The wrap tube's center line, from the left dropout end to the right one."""
    return wrap_geometry(nodes, values).path


def wrap_geometry(nodes: dict, values: dict) -> Wrap:
    """The wrap of the solved nodes (`ss_top_l` and `ss_top_r` at +-s / 2, `ss_top` the ring's
    center on the seat tube's axis, the dropout nodes, `bb` and `seat_tube_top`) and the
    inputs. WrapError when the ring has no radius or the join does not fit; BendError when the
    seat stay's bends do not fit."""
    stay_tube = Tube("seat_stay_l", "ss_top_l", "ss_dropout_l", values["seat_stay_od"],
                     values["seat_stay_wall"],
                     bends=tuple(b for _, b in active(values, "seat_stay")))
    return _wrap_of(nodes, stay_tube, values["ss_wrap_radius"], length_inputs(values))


def tube_wrap(nodes: dict, tube: Tube) -> Wrap:
    """The wrap of a wrap-around seat stay `tube` of a solved frame (its `wrap_radius` is
    `ss_wrap_radius`; its `bends` the seat stay's): the same as `wrap_geometry`, from the
    frame's tube instead of the inputs. The left half is built, whichever side `tube` is."""
    stay = Tube("seat_stay_l", "ss_top_l", "ss_dropout_l", tube.od, tube.wall, bends=tube.bends)
    names = ("ss_top_style", "ss_wrap_radius", "seat_stay_od")
    return _wrap_of(nodes, stay, tube.wrap_radius, names)


def tube_path(nodes: dict, tube: Tube) -> Path:
    """The whole wrap tube's center line from `tube`'s own dropout node: the left stay's path
    for the left tube, and its mirror image for the right one (from the right dropout node,
    through the ring, to the left)."""
    path = tube_wrap(nodes, tube).path
    if tube.name.endswith("_l"):
        return path
    return Path(tuple(_mirrored(p) for p in path.pieces))


def half_path(nodes: dict, tube: Tube) -> Path:
    """The wrap tube's first half from `tube`'s own dropout node: its stay, its join and half
    the ring, to the ring's front, where the tube turns back. What a side view draws, since
    the other half, mirrored, lies exactly over it."""
    pieces = tube_path(nodes, tube).pieces
    half = (len(pieces) - 1) // 2  # index of the ring, the middle piece
    ring = pieces[half]
    front = Arc(ring.center, ring.start, ring.point_at(ring.length / 2), ring.radius,
                ring.angle / 2, ring.start_dir, ring.inward)
    return Path(pieces[:half] + (front,))


def _wrap_of(nodes: dict, stay_tube: Tube, rho: float, names: tuple[str, ...]) -> Wrap:
    """The wrap of the left stay `stay_tube` (nodes `ss_top_l`, `ss_dropout_l`, its bends and
    OD), join radius `rho`; `names` are the inputs a refusal that the join does not fit names."""
    top, dropout, center = nodes["ss_top_l"], nodes["ss_dropout_l"], nodes["ss_top"]
    axis = _unit(_sub(nodes["seat_tube_top"], nodes["bb"]))
    forward = (axis[2], 0.0, -axis[0])
    radius = top[1]
    if radius <= EPS:
        raise WrapError(
            f"The wrap's ring has no radius: the seat stay spacing at the top is "
            f"{2 * radius:.2f} mm, and must be above 0 (ss_top_style, ss_overlap, "
            f"seat_tube_od, seat_stay_od).",
            ("ss_top_style", "ss_overlap", "seat_tube_od", "seat_stay_od"))
    def no_fit(why: str) -> WrapError:
        return WrapError(f"The wrap's join does not fit: {why} ({', '.join(names)}).", names)

    tangent = 0.0
    for _ in range(_MAX_TURNS):
        corner = _sub(top, _mul(forward, tangent))
        if math.dist(dropout, corner) <= tangent:
            raise no_fit(f"its tangent length {tangent:.1f} mm is longer than the stay")
        stay = path_of({**nodes, "ss_top_l": corner}, stay_tube)
        leg = stay.end_tangent
        turn = math.acos(max(-1.0, min(1.0, _dot(leg, forward))))
        if turn > math.pi - 1e-6:
            raise no_fit("the stay meets the ring head on")
        wanted = rho * math.tan(turn / 2)
        if abs(wanted - tangent) < 1e-12:
            break
        tangent = wanted
    else:
        raise no_fit("its corner did not settle")
    last = stay.pieces[-1]
    last_leg = last.length if isinstance(last, Line) else 0.0
    if tangent > last_leg + EPS:
        raise no_fit(f"its tangent length {tangent:.1f} mm is longer than the {last_leg:.1f} mm "
                     f"straight leg before it")

    pieces = list(stay.pieces)
    join = None
    if turn > EPS:
        start = _sub(corner, _mul(leg, tangent))
        pieces[-1:] = [Line(last.start, start, last_leg - tangent)] if last_leg - tangent > EPS \
            else []
        inward = _unit(_sub(forward, _mul(leg, _dot(leg, forward))))
        join = Arc(_add(start, _mul(inward, rho)), start, top, rho, turn, leg, inward)
        pieces.append(join)
    left = tuple(pieces)
    ring = Arc(center, top, (top[0], -top[1], top[2]), radius, math.pi, forward,
               _unit(_sub(center, top)))
    right = tuple(_mirrored_reversed(p) for p in reversed(left))
    return Wrap(
        Path(left + (ring,) + right), stay, join, ring, right[0] if join else None, corner,
        tangent, turn, center, axis, forward, radius, sum(p.length for p in left), last_leg)


def _mirrored_reversed(piece):
    """The piece in the plane y = 0 (y -> -y), run backwards."""
    if isinstance(piece, Line):
        return Line(_mirror(piece.end), _mirror(piece.start), piece.length)
    start = _mirror(piece.end)
    center = _mirror(piece.center)
    return Arc(center, start, _mirror(piece.start), piece.radius, piece.angle,
               _mul(_mirror(piece.tangent_at(piece.length)), -1.0), _unit(_sub(center, start)))


def _mirrored(piece):
    """The piece in the plane y = 0 (y -> -y), run the same way."""
    if isinstance(piece, Line):
        return Line(_mirror(piece.start), _mirror(piece.end), piece.length)
    return Arc(_mirror(piece.center), _mirror(piece.start), _mirror(piece.end), piece.radius,
               piece.angle, _mirror(piece.start_dir), _mirror(piece.inward))


def _mirror(p: Vec3) -> Vec3:
    return (p[0], -p[1], p[2])


def _sub(p: Vec3, q: Vec3) -> Vec3:
    return (p[0] - q[0], p[1] - q[1], p[2] - q[2])


def _add(p: Vec3, q: Vec3) -> Vec3:
    return (p[0] + q[0], p[1] + q[1], p[2] + q[2])


def _mul(v: Vec3, k: float) -> Vec3:
    return (v[0] * k, v[1] * k, v[2] * k)


def _dot(u: Vec3, v: Vec3) -> float:
    return u[0] * v[0] + u[1] * v[1] + u[2] * v[2]


def _unit(v: Vec3) -> Vec3:
    n = math.sqrt(_dot(v, v))
    return (v[0] / n, v[1] / n, v[2] / n)
