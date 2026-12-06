# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Tube tapers (PRD 5.2): the profile, and each tube's tapered end as a node.

A tube's outside diameter at distance s along it from its tapered end, where the tube
physically ends, is `taper_od + (od - taper_od) s / taper_length` up to s = taper_length, and
`od` beyond. A stay or blade tapering at its dropout end physically ends at its tang
(`sabcad.dropouts.tube_end`); every other tapered end is its node. The bore is that diameter
less twice the wall. A tube is straight when `taper_length` is 0 or `taper_od` is `od`. For a
bent tube (`Tube.bends`, sabcad.curves) s is measured along the developed length of its
center line.
"""

import math
from dataclasses import replace

from .curves import path_of
from .dropouts import TANG_DISTANCE, has_tang, tube_end
from .model import Frame, Tube

# Per tube: the end of the tube (its `start` or `end` node) each tapered-end choice is at.
_END_OF = {
    "top_tube": {"seat": "start", "head": "end"},
    "down_tube": {"bb": "start", "head": "end"},
    "seat_tube": {"bb": "start", "top": "end"},
    "chainstay": {"bb": "start", "dropout": "end"},
    "seat_stay": {"top": "start", "dropout": "end"},
    "fork_blade": {"crown": "start", "dropout": "end"},
    "steerer": {"crown": "start", "top": "end"},
    "head_tube": {"bottom": "start", "top": "end"},
}


# The dropout style input of each stay or blade.
_STYLE_INPUT = {"chainstay": "rear_dropout", "seat_stay": "rear_dropout",
                "fork_blade": "front_dropout"}


def _base(name: str) -> str:
    """'chainstay_l' -> 'chainstay'; the names of the main tubes are their own."""
    return name[:-2] if name.endswith(("_l", "_r")) else name


def _straight(od: float, taper_od: float, length: float) -> bool:
    return length <= 0 or math.isclose(taper_od, od, abs_tol=1e-9)


def od_at(tube: Tube, d_from_node: float) -> float:
    """The outside diameter at distance `d_from_node` along the axis from `tube.taper_node`.
    Nearer than the physical end (`taper_offset`) it is `taper_od`."""
    if tube.taper_node is None or _straight(tube.od, tube.taper_od, tube.taper_length):
        return tube.od
    s = max(0.0, d_from_node - tube.taper_offset)
    if s >= tube.taper_length:
        return tube.od
    return tube.taper_od + (tube.od - tube.taper_od) * s / tube.taper_length


def od_along(tube: Tube, s: float, length: float) -> float:
    """The outside diameter at distance `s` along the center line of a tube of developed
    length `length`, measured from its dropout node (`tube.end`). A wrap-around seat stay is one
    tube with a dropout end at each end, each tapering from its own: `s` is measured from the
    nearer one."""
    if tube.taper_node is None:
        return tube.od
    if tube.wrap_radius:
        s = min(s, length - s)
    return od_at(tube, s if tube.taper_node == tube.end else length - s)


def developed_length(frame: Frame, tube: Tube) -> float:
    """The length of the tube's center line between its nodes, along its bends; a wrap-around
    seat stay's, the whole tube's, from one dropout node to the other, through the ring."""
    if not tube.bends and not tube.wrap_radius:
        return math.dist(frame.nodes[tube.start], frame.nodes[tube.end])
    return path_of(frame.nodes, tube).length


def is_straight(values: dict, base: str) -> bool:
    """Whether the tube `base` ("seat_stay", "top_tube", ...) is straight in the inputs."""
    return _straight(values[f"{base}_od"], values[f"{base}_taper_od"],
                     values[f"{base}_taper_length"])


def end_od(values: dict, base: str, end: str) -> float:
    """The outside diameter at the tapered-end choice `end` ("top", "bb", ...) of the tube
    `base`, from the inputs alone: `taper_od` when the tube tapers there, else its `od`. A
    taper from the other end counts as reaching it only past the tube's length, which
    validation refuses (FR-5)."""
    if not is_straight(values, base) and values[f"{base}_taper_end"] == end:
        return values[f"{base}_taper_od"]
    return values[f"{base}_od"]


def od_at_point(nodes: dict, tube: Tube, point) -> float:
    """The outside diameter where the tube's center line passes `point`, a point on it: the
    profile at `point`'s distance from `taper_node`. For a tube with no tang."""
    if tube.taper_node is None:
        return tube.od
    return od_at(tube, math.dist(nodes[tube.taper_node], point))


def _physical_end(frame: Frame, tube: Tube, node: str):
    """Where the tube physically ends at `node`: a stay or blade's dropout end is its tang,
    unless its dropout has no tang (`Tube.tang`)."""
    if node == tube.end and tube.tang:
        return tube_end(frame, tube.name)
    return frame.nodes[node]


def _tang_cut(frame: Frame, tube: Tube) -> float:
    """How far the tube's physical end at its dropout node is along it from that node."""
    return math.dist(frame.nodes[tube.end], _physical_end(frame, tube, tube.end))


def od_at_node(frame: Frame, tube: Tube, node: str) -> float:
    """The outside diameter at the tube's physical end at `node`, its start or its end."""
    if node not in (tube.start, tube.end):
        raise ValueError(f"{node!r} is not an end of the tube {tube.name!r}.")
    if tube.taper_node is None:
        return tube.od
    if tube.wrap_radius and node == tube.start:  # the ring, at the large diameter
        return tube.od
    if tube.bends or tube.wrap_radius:  # along the curve: the tang's physical end, or the far node
        length = developed_length(frame, tube)
        return od_along(tube, _tang_cut(frame, tube) if node == tube.end else length, length)
    return od_at(tube, math.dist(frame.nodes[tube.taper_node],
                                 _physical_end(frame, tube, node)))


def outline_profile(frame: Frame, tube: Tube, f0: float = 0.0,
                    f1: float = 1.0) -> list[tuple[float, float]] | None:
    """The tube's outline as (fraction, OD) breakpoints for a drawing, or None when it is
    straight. Fractions are of the length from `tube.start` to `tube.end` (along the curve when
    bent),
    restricted to the part f0..f1 and rescaled so that part runs 0..1. The ends of the part
    are always there; between them, only where the profile bends (the taper's flat start at
    a tang, and its far end). A projection is linear, so a drawing scales these by its own
    length for the tube."""
    if tube.taper_node is None:
        return None
    length = developed_length(frame, tube)
    if tube.wrap_radius:  # a taper at each end of the whole tube: symmetric
        bends = [tube.taper_offset, tube.taper_offset + tube.taper_length]
        distances = sorted(bends + [length - d for d in bends])
        fractions = sorted([f0, f1] + [d / length for d in distances if f0 < d / length < f1])
        kept = [f for i, f in enumerate(fractions) if i == 0 or f - fractions[i - 1] > 1e-9]
        return [((f - f0) / (f1 - f0), od_along(tube, f * length, length)) for f in kept]
    from_start = tube.taper_node == tube.start

    def fraction(d: float) -> float:
        return d / length if from_start else 1 - d / length

    def distance(f: float) -> float:
        return f * length if from_start else (1 - f) * length

    bends = [tube.taper_offset, tube.taper_offset + tube.taper_length]
    fractions = sorted([f0, f1] + [f for f in map(fraction, bends) if f0 < f < f1])
    kept: list[float] = []
    for f in fractions:
        if not kept or f - kept[-1] > 1e-9:
            kept.append(f)
        elif f == f1 and len(kept) > 1:  # a bend within 1e-9 of the end is the end
            kept[-1] = f1
    return [((f - f0) / (f1 - f0), od_at(tube, distance(f))) for f in kept]


def radii_along(frame: Frame, tube: Tube, start: float, length: float):
    """The radii of the part of the tube that runs from `start` to `start + length` along its
    center line from its dropout node, as (distance from the part's far end, radius) pairs where
    the profile bends and at both ends, nearest first; None when the tube is straight. What
    a drawing of a part of a tube (a wrap-around seat stay's half, or its join) scales its
    outline by."""
    if tube.taper_node is None:
        return None
    total = developed_length(frame, tube)
    end = start + length
    kinks = (tube.taper_offset, tube.taper_offset + tube.taper_length)
    if tube.wrap_radius:  # a taper from each dropout end: the mirror's kinks too
        kinks += tuple(total - d for d in kinks)
    marks = {start, end, *(d for d in kinks if start < d < end)}
    return sorted((end - d, od_along(tube, d, total) / 2) for d in marks)


def physical_length(frame: Frame, tube: Tube) -> float:
    """The tube's length between its physical ends: a stay or blade stops at its tang. A bent
    tube's is along its center line."""
    if tube.wrap_radius:  # a tang at each end
        return developed_length(frame, tube) - 2 * _tang_cut(frame, tube)
    if tube.bends:
        return developed_length(frame, tube) - _tang_cut(frame, tube)
    return math.dist(_physical_end(frame, tube, tube.start),
                     _physical_end(frame, tube, tube.end))


def attach(frame: Frame, values: dict) -> Frame:
    """The frame with each tube's taper from the inputs: `taper_node`, `taper_od`,
    `taper_length` and `taper_offset`. A straight tube has no `taper_node`, its own
    diameter as `taper_od` and a length of 0."""
    tubes = []
    for tube in frame.tubes:
        base = _base(tube.name)
        if base in TANG_DISTANCE:  # as sabcad_3d.solids: a plate has no tang
            tube = replace(tube, tang=has_tang(values[_STYLE_INPUT[base]]))
        taper_od = values[f"{base}_taper_od"]
        length = values[f"{base}_taper_length"]
        if _straight(tube.od, taper_od, length):
            tubes.append(replace(tube, taper_node=None, taper_od=tube.od, taper_length=0.0,
                                 taper_offset=0.0))
            continue
        at = _END_OF[base][values[f"{base}_taper_end"]]
        node = tube.start if at == "start" else tube.end
        offset = 0.0
        if tube.tang and node == tube.end:
            offset = math.dist(frame.nodes[node], tube_end(frame, tube.name))
        tubes.append(replace(tube, taper_node=node, taper_od=taper_od, taper_length=length,
                             taper_offset=offset))
    return replace(frame, tubes=tuple(tubes))
