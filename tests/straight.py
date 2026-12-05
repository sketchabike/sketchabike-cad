# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The design these tests were recorded on: the defaults with every tube straight.

The defaults curve the stays and the fork blades (PRD 5.2); a baseline recorded on straight
tubes, or a hand construction that assumes them, names its design with `straight_defaults()`
rather than letting a later change of the defaults move it. The bend values are those the
inputs had when format 6 was current, written out here, and every offset is 0."""

from sabcad.params import defaults

STRAIGHT_CURVES = {
    f"{tube}_bend{k}_{what}": value
    for tube, positions, plane in (("chainstay", (150.0, 250.0), 0.0),
                                   ("seat_stay", (250.0, 400.0), 0.0),
                                   ("fork_blade", (60.0, 150.0), 90.0))
    for k, pos in enumerate(positions, 1)
    for what, value in (("pos", pos), ("offset", 0.0), ("plane", plane), ("radius", 150.0))
}


def straight_defaults() -> dict:
    """The defaults of the design with straight stays and blades."""
    return {**defaults(), **STRAIGHT_CURVES}
