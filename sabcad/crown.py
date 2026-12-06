# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The flat fork crown's measures (PRD 6.3, FR-10), shared by the 3D model, the Side view and
the refusal of blades that overlap the steerer (FR-5). The crown has no inputs: it follows the
blade spacing at the crown and the blade's and steerer's ODs at their crown ends.

In plan it is a stadium, the blade spacing long, its semicircular ends centered on the blades;
CROWN_HEIGHT along the steering axis with its top face at the crown race.
"""

CROWN_HEIGHT = 20.0  # mm along the steering axis
CROWN_WALL = 4.0  # mm of crown around a blade's socket: the stadium's end radius is OD/2 + this
SOCKET_DEPTH = 15.0  # mm a blade enters the crown, from the crown's bottom face
CROWN_CLEARANCE = 2.0  # mm: a blade's socket clears the steerer's bore by at least this
