# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Reference frames transcribed from specs/reference-frames.md (test data, not product code).

HW1 / HW2 are the hand-worked examples (diamond and Hellenic). They share
the side-view nodes and derived numbers; the seat stay junction and 3D lengths differ.

Published frames (RF-2 Wilde Mean Jean S/M/L/XL, and RF-3 to RF-6 from "Complete frames
from published manufacturer charts": Merckx AMX-1 54, Time Alpe d'Huez S, Trek X-Caliber 8
18.5", Specialized Hellga M):
- Inputs: angles, head tube length, BB drop, chainstay, A-C (fork_length), offset
  (fork_rake) from the chart; everything else is the PRD 5.2 default.
- Wheel radius (both wheels) as the "Cross-checks" section says: BSD/2 + tire width
  (Merckx 311 + 23, Time 311 + 28, Wilde 311 + 33 = 344); published BB height + BB drop
  for the Trek (316 + 53) and Specialized (316 + 60).
- lower_stack = the implied lower stack in the cross-check table.
- top_tube_head_offset = 34 for Wilde ("Headtube extension", mapping unconfirmed);
  default 20 otherwise.
- seat_tube_length = the chart's centre-to-top length if given (Time, Trek, Specialized);
  else chart centre-to-centre + seat_tube_extension (Wilde); else 520 + 20 (Merckx, no
  seat tube length in the chart).
- top_tube_length (actual) is not in any chart: the test derives it with actual_top_tube()
  from the published reach and stack.
- Published checks: trail and effective_top_tube for every frame; front_center and
  wheelbase where the chart gives them. The Trek's front_center is derived, not a
  published chart value, and is therefore not used as a check.
"""

import math

from straight import straight_defaults


def _values(**overrides):
    # Published geometry is of straight-tubed frames; the default stays taper (PRD 5.2)
    values = dict(straight_defaults(), seat_stay_taper_length=0.0, chainstay_taper_length=0.0)
    values.update({k: float(v) for k, v in overrides.items()})
    return values


# --- Hand-worked examples -------------------------------------------------------------

# PRD 5.2 defaults, except the four O.L.D./stay-end inputs the hand-worked examples fix
# (specs/reference-frames.md, note on O.L.D. and FR-11): stay ends at y = +-64.5 on the
# rear plate mid-plane (123 / 2 + 6 / 2), fork blade ends at y = +-(94 / 2 + 6 / 2) = +-50;
# and the chainstay inset at the BB shell face, -2.98 (an overhang), which gives a derived
# spacing at the BB just under 48 mm (PRD 5.4). The seat stay offset is 25, the value the
# hand-worked seat stay junction and lengths were worked at; the PRD default has since moved
# to 28.
HW_INPUTS = _values(rear_old=123, front_old=94, cs_spacing_dropout=129,
                    ss_spacing_dropout=129, cs_inset_bb=-2.98, seat_stay_offset=25)

HW1 = {
    "values": dict(HW_INPUTS, layout="diamond"),
    # Side-view nodes (x, z), mm; y = 0.
    "nodes": {
        "rear_axle": (-414.126, 70.000),
        "front_axle": (594.013, 70.000),
        "crown_race": (437.728, 405.373),
        "head_tube_bottom": (434.019, 416.786),
        "head_tube_top": (390.757, 549.933),
        "tt_ht": (396.937, 530.912),
        "dt_ht": (424.749, 445.317),
        "st_tt": (-152.033, 497.278),
    },
    "numbers": {
        "stack": 549.933,
        "reach": 390.757,
        "effective_top_tube": 558.889,
        "top_tube_slope": 3.506,
        "seat_tube_ctc": 520.000,
        "down_tube_length": 615.402,
        "front_center": 598.123,
        "wheelbase": 1008.138,
        "trail": 63.157,
        "bb_height": 270.000,
    },
    # PRD 5.4; the seat stay lengths are for ss_overlap 8.0 (PRD 5.2 default), the stays'
    # spacing at the top 28.6 (FR-5a): the same geometry as before the overlap was an input.
    "seat_stay_junction": (-144.724, 473.371),
    # PRD 5.3/5.4: the chainstay centre spacing at the BB derived from cs_inset_bb.
    "cs_spacing_bb": 47.992,
    "chainstay_length_3d": 421.949,
    "seat_stay_length_3d": 487.653,
    "tolerance": 0.01,
}

HW2 = {
    "values": dict(HW_INPUTS, layout="hellenic"),
    "nodes": HW1["nodes"],
    "numbers": HW1["numbers"],
    "seat_stay_junction": (-32.258, 504.617),
    "cs_spacing_bb": HW1["cs_spacing_bb"],
    "chainstay_length_3d": HW1["chainstay_length_3d"],
    "seat_stay_length_3d": 580.719,
    "tolerance": 0.01,
}


# --- Published frames -----------------------------------------------------------------

def _frame(name, values, reach, stack, published):
    return {"name": name, "values": values, "reach": float(reach),
            "stack": float(stack), "published": published}


def _wilde(size, head_angle, seat_angle, head_tube_length, seat_tube_ctc,
           ett, stack, reach, trail, lower_stack):
    return _frame(
        f"Wilde Mean Jean {size}",
        _values(head_angle=head_angle, seat_angle=seat_angle,
                head_tube_length=head_tube_length,
                seat_tube_length=seat_tube_ctc + 20, seat_tube_extension=20,
                chainstay_length=415, fork_length=398, fork_rake=49, bb_drop=66,
                top_tube_head_offset=34, lower_stack=lower_stack,
                rear_wheel_radius=344, front_wheel_radius=344),
        reach, stack, {"trail": trail, "effective_top_tube": ett},
    )


WILDE_S = _wilde("S", 71, 74.5, 130, 460, 527.5, 558, 373, 66, 12.2)
WILDE_M = _wilde("M", 71.5, 74, 140, 480, 538, 569, 375, 63, 11.8)
WILDE_L = _wilde("L", 72, 73.5, 160, 510, 559, 590, 384, 60, 11.9)
WILDE_XL = _wilde("XL", 72, 73.5, 180, 530, 579, 609, 398, 60, 11.9)

MERCKX_AMX1_54 = _frame(
    "Eddy Merckx AMX-1 2010 54",
    _values(seat_angle=72.2, head_angle=73.1, head_tube_length=216,
            seat_tube_length=520 + 20, chainstay_length=414, bb_drop=67,
            fork_length=365, fork_rake=43, lower_stack=2.1,
            rear_wheel_radius=311 + 23, front_wheel_radius=311 + 23),
    388, 610,
    {"trail": 57.4, "effective_top_tube": 583.0, "front_center": 602.0,
     "wheelbase": 1006.0},
)

TIME_ALPE_S = _frame(
    "Time Alpe d'Huez 2025 S",
    _values(seat_angle=74.0, head_angle=72.5, head_tube_length=142,
            seat_tube_length=470, chainstay_length=410, bb_drop=65,
            fork_length=368, fork_rake=43, lower_stack=2.0,
            rear_wheel_radius=311 + 28, front_wheel_radius=311 + 28),
    377, 538,
    {"trail": 61.0, "effective_top_tube": 531.0, "front_center": 575.0,
     "wheelbase": 976.0},
)

TREK_XCAL8_185 = _frame(
    "Trek X-Caliber 8 2016 18.5in",
    _values(seat_angle=72.3, head_angle=69.6, head_tube_length=100,
            seat_tube_length=444, chainstay_length=445, bb_drop=53,
            fork_length=505, fork_rake=51, lower_stack=1.2,
            rear_wheel_radius=316 + 53, front_wheel_radius=316 + 53),
    428, 601,
    {"trail": 83.0, "effective_top_tube": 620.0, "wheelbase": 1128.0},
)

HELLGA_M = _frame(
    "Specialized Hellga 2016 M",
    _values(seat_angle=73.5, head_angle=70.5, head_tube_length=110,
            seat_tube_length=430, chainstay_length=455, bb_drop=60,
            fork_length=467, fork_rake=47, lower_stack=4.3,
            rear_wheel_radius=316 + 60, front_wheel_radius=316 + 60),
    400, 590,
    {"trail": 83.0, "effective_top_tube": 575.0, "front_center": 640.0,
     "wheelbase": 1088.0},
)

PUBLISHED_FRAMES = (MERCKX_AMX1_54, TIME_ALPE_S, TREK_XCAL8_185, HELLGA_M,
                    WILDE_S, WILDE_M, WILDE_L, WILDE_XL)

# Tolerances (mm) for the published checks.
PUBLISHED_TOLERANCE = {"trail": 1.5, "effective_top_tube": 1.0,
                       "front_center": 1.0, "wheelbase": 1.0}


def actual_top_tube(values: dict, reach: float, stack: float) -> float:
    """Actual top tube length that puts the head tube top at the published (reach, stack).

    Distance from the seat tube/top tube intersection (seat tube line, seat_tube_length -
    seat_tube_extension from the BB) to the point top_tube_head_offset below the head tube
    top along the steering axis, with the head tube top at (reach, stack).

    Feeding this back into the solver reproduces reach and stack by construction, so the
    solved reach and stack are NOT evidence; only trail, effective top tube, front centre
    and wheelbase are independent checks.
    """
    sa = math.radians(values["seat_angle"])
    ha = math.radians(values["head_angle"])
    ctc = values["seat_tube_length"] - values["seat_tube_extension"]
    sx, sz = -ctc * math.cos(sa), ctc * math.sin(sa)
    off = values["top_tube_head_offset"]
    tx = reach + off * math.cos(ha)
    tz = stack - off * math.sin(ha)
    return math.hypot(tx - sx, tz - sz)
