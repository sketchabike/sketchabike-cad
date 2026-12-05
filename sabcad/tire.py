# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The rear tire as the drawings show it (PRD 5.2, FR-19, FR-19a).

The tire is a torus about the rear axle (axis along y): tube radius w/2, its center circle of
radius R - w/2 in the bike's center plane, R = rear_wheel_radius and w = rear_tire_width. It is a
reference only: drawn, never dimensioned, never in the STL, never refused or warned.
"""

import math

from sabcad.drawing.primitives import Arc
from sabcad.model import Frame, Vec3


def tire_side(frame: Frame, values: dict) -> list[Arc]:
    """The tire in the side view: its outer circle (radius R) and inner circle (radius R - w),
    in the `ref` style, about the rear axle, only where they lie in the rear triangle: the
    sector ahead of the axle between the chainstay's chord direction (axle to its BB end node)
    and the seat stay's (axle to its top end node), the sector that holds the seat tube and the
    BB. A tire wider than the wheel radius has no inner circle.

    The sector is never backwards: the seat stay's top node lies on the seat tube (or the top
    tube) above the BB, which is ahead of the axle, so from the axle it is counterclockwise of
    the chainstay's BB end, the chainstay direction is in (-90, 90) degrees and the sweep is
    between 0 and 180 degrees, exclusive (tests/test_tire.py pins it over a grid of the inputs
    that move the nodes). A design that broke that would be refused before it is drawn, so no
    check is made here."""
    nodes = {t.name: t for t in frame.tubes}
    axle = frame.nodes["rear_axle"]

    def direction(tube: str) -> float:
        node = frame.nodes[nodes[tube].start]
        return math.degrees(math.atan2(node[2] - axle[2], node[0] - axle[0]))

    start, end = direction("chainstay_l"), direction("seat_stay_l")
    radius, width = values["rear_wheel_radius"], values["rear_tire_width"]
    return [Arc((axle[0], axle[2]), r, start, end, "ref")
            for r in (radius, radius - width) if r > 0]


def tire_section(axle: Vec3, d: tuple[float, float, float],
                 values: dict) -> tuple[Vec3, float]:
    """The tire's section in a stay pair's common plane: its center, a model point, and its
    radius. The plane holds the rear axle line and the pair's side-view direction `d` (a unit
    vector (dx, 0, dz)); the torus meets it in two circles of radius w/2, centered R - w/2 either
    side of the axle along d, and the one ahead of the axle, towards the stays' far end, is
    the one the stays meet. `axle` is the pair's left dropout node: its x and z are the axle's."""
    radius, width = values["rear_wheel_radius"], values["rear_tire_width"]
    reach = radius - width / 2
    return (axle[0] + reach * d[0], 0.0, axle[2] + reach * d[2]), width / 2
