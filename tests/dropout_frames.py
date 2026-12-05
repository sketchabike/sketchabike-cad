# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Solved frames shared by the dropout tests (PRD FR-11)."""

from straight import straight_defaults
from sabcad.solve import solve


# Both stays straight: the default design's stays taper (PRD 5.2), and the tests that pin
# what a straight design gives (FR-5 straight invariance) override them with this.
STRAIGHT_STAYS = {"seat_stay_taper_length": 0.0, "chainstay_taper_length": 0.0}


def values(**overrides):
    """The default inputs, with `overrides`."""
    return {**straight_defaults(), **overrides}


def frame(**overrides):
    """The solved frame of the default inputs, with `overrides` (diamond unless given)."""
    return solve(values(**overrides))


# The chainstay-length cases: a short, narrow chainstay on a narrow BB, valid with any style.
BASE = dict(bb_drop=0, bb_shell_width=60, cs_inset_bb=-20, chainstay_od=10, bb_shell_od=20,
            rear_old=90, cs_spacing_dropout=96, ss_spacing_dropout=96)


def sweep():
    """The range ends of the dropout inputs (PRD FR-5, FR-11): every rear x front style;
    `rear_old` {90, 200} x `dropout_thickness` {2, 20} x stay and blade ODs {10, 60}; and each
    stay spacing at either face of its plate. Some combinations are invalid; `check()` says."""
    from sabcad.dropouts import FRONT_STYLES, REAR_STYLES, plate_faces
    grid = []
    for old in (90.0, 200.0):
        for thickness in (2.0, 20.0):
            inner, outer = plate_faces(old, thickness)
            for od in (10.0, 60.0):
                for cs in (2 * inner, 2 * outer):
                    for ss in (2 * inner, 2 * outer):
                        grid.append(dict(
                            rear_old=old, dropout_thickness=thickness, chainstay_od=od,
                            seat_stay_od=od, fork_blade_od=od, cs_spacing_dropout=cs,
                            ss_spacing_dropout=ss))
    return [values(rear_dropout=rear, front_dropout=front, **cell)
            for rear in REAR_STYLES for front in FRONT_STYLES for cell in grid]


def valid_sweep():
    """Each (values, frame) of `sweep()` that `check()` accepts."""
    from sabcad.validate import check
    out = []
    for v in sweep():
        frame_, problems = check(v)
        if not problems:
            out.append((v, frame_))
    return out
