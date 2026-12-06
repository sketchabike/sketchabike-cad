# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown's measures (PRD 6.3, FR-10), shared by the 3D model, the Side view and
the refusal of blades that overlap the steerer (FR-5). The crown has no inputs: it follows the
blade spacing at the crown and the blade's and steerer's ODs at their crown ends.

In plan it is a stadium, the blade spacing long, its semicircular ends centered on the blades,
joined by a round boss about the steering axis (CROWN_WALL of crown round the steerer's bore, so
a wide steerer never breaks the walls); CROWN_HEIGHT along the steering axis with its top face
at the crown race.
"""

from sabcad.model import Frame, Tube
from sabcad.tapers import developed_length, od_along, od_at_node

CROWN_HEIGHT = 20.0  # mm along the steering axis
CROWN_WALL = 4.0  # mm of crown round a blade's end and round the steerer's bore: OD / 2 + this
SOCKET_DEPTH = 15.0  # mm a blade enters the crown, from the crown's bottom face
CROWN_CLEARANCE = 2.0  # mm: a blade's socket clears the steerer's bore by at least this


def crown_ods(frame: Frame) -> tuple[float, float]:
    """(blade OD, steerer OD) at their crown ends, tapers applied. The crown's plan is the
    stadium of the blade (end radius blade OD / 2 + CROWN_WALL) and a round boss of radius
    steerer OD / 2 + CROWN_WALL about the steering axis; the Side outline is as deep across
    the axis as the wider of the two, plus twice CROWN_WALL."""
    tubes = {t.name: t for t in frame.tubes}
    blade, steerer = tubes["fork_blade_l"], tubes["steerer"]
    return od_at_node(frame, blade, blade.start), od_at_node(frame, steerer, steerer.start)


def socket_od(frame: Frame, blade: Tube, along: float) -> float:
    """The width of a blade's socket: the blade's largest OD between the crown race, where it
    starts, and `along` mm down it (where it leaves the crown's bottom face). The profile is
    linear along a taper, so that is the larger of the OD at those two places."""
    length = developed_length(frame, blade)
    return max(od_at_node(frame, blade, blade.start),
               od_along(blade, length - min(along, length), length))
