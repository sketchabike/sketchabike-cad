# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown's measures (PRD 6.3, FR-10), shared by the 3D model, the Side view and
the refusal of blades that overlap the steerer (FR-5). The crown has no inputs: it follows the
blade spacing at the crown, the blades' socket width W and the steerer's OD at its crown end.

In plan it is a stadium, the blade spacing long, its semicircular ends (radius W / 2 + CROWN_WALL)
centered on the blades,
joined by a round boss about the steering axis (CROWN_WALL of crown round the steerer's bore, so
a wide steerer never breaks the walls); CROWN_HEIGHT along the steering axis with its top face
at the crown race.
"""

import math

from sabcad.curves import path_of
from sabcad.model import Frame, Tube, Vec3
from sabcad.tapers import developed_length, od_along, od_at_node

CROWN_HEIGHT = 20.0  # mm along the steering axis
CROWN_WALL = 4.0  # mm of crown round a blade's end and round the steerer's bore: OD / 2 + this
SOCKET_DEPTH = 15.0  # mm a blade enters the crown, from the crown's bottom face
CROWN_CLEARANCE = 2.0  # mm: a blade's socket clears the steerer's bore by at least this


def steering_up(frame: Frame) -> Vec3:
    """The unit vector up the steering axis."""
    n = frame.nodes
    bottom, top = n["head_tube_bottom"], n["head_tube_top"]
    span = math.dist(bottom, top)
    return tuple((t - b) / span for b, t in zip(bottom, top))


def blade_leg(frame: Frame, blade: Tube) -> Vec3:
    """The unit direction of the blade's end leg at the crown, pointing down the blade."""
    n = frame.nodes
    if blade.bends:
        return tuple(-t for t in path_of(n, blade).end_tangent)
    chord = [e - s for s, e in zip(n[blade.start], n[blade.end])]
    length = math.sqrt(sum(c * c for c in chord))
    return tuple(c / length for c in chord)


def socket_width(frame: Frame) -> float:
    """W, the width of a blade's socket: the blade's largest OD inside it, between the socket
    floor (CROWN_HEIGHT - SOCKET_DEPTH below the crown race along the steering axis) and the
    crown's bottom face (CROWN_HEIGHT below it), each measured down the blade's end leg. Above
    the floor the crown is solid, so a blade fatter there does not widen the socket. The profile
    is linear along a taper, so the larger of the ODs at those two places. Both blades are
    alike."""
    blade = next(t for t in frame.tubes if t.name == "fork_blade_l")
    cosine = -sum(c * u for c, u in zip(blade_leg(frame, blade), steering_up(frame)))
    if not cosine > 0:
        raise ValueError("The fork blade's end leg does not run down the steering axis at the "
                         "crown")
    length = developed_length(frame, blade)
    return max(od_along(blade, length - min(drop / cosine, length), length)
               for drop in (CROWN_HEIGHT - SOCKET_DEPTH, CROWN_HEIGHT))


def crown_ods(frame: Frame) -> tuple[float, float, float]:
    """(B, W, T): the blade's OD at its crown end, the sockets' width W (`socket_width`) and the
    steerer's OD at its crown end, tapers applied. The crown's plan is the stadium of the
    blades (end radius W / 2 + CROWN_WALL) and a round boss of radius T / 2 + CROWN_WALL about
    the steering axis; the Side outline is as deep across the axis as the wider of W and T, plus
    twice CROWN_WALL. The blades' spacing is refused below B + T + CROWN_CLEARANCE and warned
    below W + T + CROWN_CLEARANCE (sabcad.validate)."""
    tubes = {t.name: t for t in frame.tubes}
    blade, steerer = tubes["fork_blade_l"], tubes["steerer"]
    return (od_at_node(frame, blade, blade.start), socket_width(frame),
            od_at_node(frame, steerer, steerer.start))
