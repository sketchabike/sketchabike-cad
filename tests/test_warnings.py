# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Design warnings (FR-5): not invalid, but warned. A chainstay that overhangs the BB shell
faces still gives a frame; `check()` attaches the warning to it. Where the warning shows:
the PDF title block (test_pdf), the web page's problem list (test_bridge), never the command
line (test_cli)."""

import math

import pytest

from data.reference_frames import HW1, HW2
from sabcad.model import DesignWarning
from sabcad.numbers import warnings_text
from straight import straight_defaults
from sabcad.validate import check

HW_OVERHANG = DesignWarning(
    ("cs_inset_bb",), "Chainstays overhang the BB shell faces by 2.98 mm (cs_inset_bb).")

# PRD FR-5: 19 mm chainstays, a common size, at the largest overhang the range allows (-20,
# reached with the other defaults: spacing 86.49 mm). Each chainstay's whole joint on the
# shell then lies past the face plane, so the stay does not touch the shell. Such a design is
# allowed with the same warning, not refused.
FLOATING = dict(straight_defaults(), chainstay_od=19.0, cs_inset_bb=-20.0)
FLOATING_OVERHANG = DesignWarning(
    ("cs_inset_bb",), "Chainstays overhang the BB shell faces by 20.00 mm (cs_inset_bb).")


def test_warning_threshold():
    """FR-5: an inset below zero overhangs the shell faces and is warned, not refused: at
    -0.01 the warning names 0.01 mm and the input. Exactly flush (0) and the default inset
    (0.5) give no warning."""
    assert straight_defaults()["cs_inset_bb"] == 0.5
    for inset in (0.0, 0.5):
        frame, problems = check(dict(straight_defaults(), cs_inset_bb=inset))
        assert problems == [] and frame.warnings == (), inset
    frame, problems = check(dict(straight_defaults(), cs_inset_bb=-0.01))
    assert problems == []
    assert frame.warnings == (DesignWarning(
        ("cs_inset_bb",), "Chainstays overhang the BB shell faces by 0.01 mm (cs_inset_bb)."),)


def test_warning_same_for_both_layouts():
    """FR-5, FR-2: the layout does not change the chainstays, so HW-1 (diamond) and HW-2
    (Hellenic), both with the inset -2.98, give the same warning."""
    for ref, layout in ((HW1, "diamond"), (HW2, "hellenic")):
        frame, problems = check(dict(ref["values"]))
        assert problems == [] and frame.layout == layout
        assert frame.warnings == (HW_OVERHANG,)


def test_warnings_text():
    """FR-5, FR-6: the warning line is "Warning: " and the message, one per warning; no
    warnings, or no frame (invalid input), give no text."""
    frame, _ = check(dict(HW1["values"]))
    assert warnings_text(frame) == ("Warning: Chainstays overhang the BB shell faces by "
                                    "2.98 mm (cs_inset_bb).")
    frame, _ = check(straight_defaults())
    assert warnings_text(frame) == ""
    frame, problems = check(dict(HW1["values"], head_angle=95.0))
    assert frame is None and problems
    assert warnings_text(frame) == ""


def _joint_y_range(frame, values: dict, lines: int = 720) -> tuple[float, float]:
    """The smallest and largest y - bb.y of the left chainstay's joint on the BB shell (mm).

    Shares no code with bb_joint: each of `lines` straight lines of the chainstay's outer
    surface, from its BB end (`cs_bb_l`) toward `cs_dropout_l`, is bisected to where it leaves
    the shell's outer cylinder (radius bb_shell_od/2, axis along y through the BB)."""
    bb, start, end = (frame.nodes[n] for n in ("bb", "cs_bb_l", "cs_dropout_l"))
    length = math.dist(start, end)
    u = [(e - s) / length for s, e in zip(start, end)]
    # Two unit vectors across the chainstay, by Gram-Schmidt from z.
    e1 = [-u[2] * u[0], -u[2] * u[1], 1 - u[2] * u[2]]
    e1 = [c / math.hypot(*e1) for c in e1]
    e2 = [u[1] * e1[2] - u[2] * e1[1], u[2] * e1[0] - u[0] * e1[2], u[0] * e1[1] - u[1] * e1[0]]
    r, shell = values["chainstay_od"] / 2, values["bb_shell_od"] / 2

    def point(n: list[float], t: float) -> list[float]:
        return [s + nc + t * uc - b for s, nc, uc, b in zip(start, n, u, bb)]

    def off_axis(n: list[float], t: float) -> float:
        x, _, z = point(n, t)
        return math.hypot(x, z)

    ys = []
    for k in range(lines):
        a = 2 * math.pi * k / lines
        n = [r * (math.cos(a) * p + math.sin(a) * q) for p, q in zip(e1, e2)]
        low, high = 0.0, length
        assert off_axis(n, low) < shell < off_axis(n, high)
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if off_axis(n, middle) < shell else (low, middle)
        ys.append(point(n, low)[1])
    return min(ys), max(ys)


def test_floating_chainstay_warned_not_refused():
    """FR-5: a chainstay whose whole joint on the shell lies past the face, so it does not
    touch the shell, is allowed with the same overhang warning, not refused. 19 mm chainstays
    at inset -20 (FLOATING): check() gives a frame, not problems, carrying exactly the
    20.00 mm overhang warning. The joint's y runs from about 34.96 to 54.00 mm, all past the
    face plane at 34, measured independently of bb_joint (the furthest point checks the
    measurement against the inset)."""
    frame, problems = check(FLOATING)
    assert problems == []
    assert frame.warnings == (FLOATING_OVERHANG,)
    face = FLOATING["bb_shell_width"] / 2
    nearest, furthest = _joint_y_range(frame, FLOATING)
    assert furthest == pytest.approx(face - FLOATING["cs_inset_bb"], abs=1e-3)
    assert nearest > face, "the whole joint lies past the face: the stay does not touch"


# --- FR-5a: seat stay tops -------------------------------------------------------------

def _partial(overlap: str, tube: str = "seat tube") -> DesignWarning:
    """Warning (a), its text exactly (FR-5a)."""
    return DesignWarning(("ss_overlap", "ss_top_style", "seat_stay_od"),
                         f"Butted seat stays overlap the {tube} by only {overlap} mm of their "
                         f"16.00 mm diameter: their ends are open past it (ss_overlap, "
                         f"ss_top_style, seat_stay_od).")


def _cross(by: str) -> DesignWarning:
    """Warning (b), crossing, its text exactly (FR-5a): on a diamond it names the seat
    tube's OD, which with the overlap sets the crossing."""
    return DesignWarning(("ss_overlap", "seat_tube_od"),
                         f"The seat stays cross by {by} mm at the top (ss_overlap, "
                         f"seat_tube_od).")


def _warnings(**changes) -> tuple[DesignWarning, ...]:
    frame, problems = check(dict(straight_defaults(), **changes))
    assert problems == [], problems
    return frame.warnings


def test_no_stay_top_warning_at_the_defaults():
    """FR-5a: the default tops (overlap 8, capped) are neither butted nor meeting, on both
    layouts."""
    for layout in ("diamond", "hellenic"):
        assert _warnings(layout=layout) == ()


def test_butted_partial_overlap_warned():
    """FR-5a: butted stays overlapping the seat tube by 12 of their 16 mm are open past it:
    warning (a) only, since the spacing 20.6 leaves the stays 4.6 mm apart. Capped, the same
    overlap is not warned."""
    assert _warnings(ss_top_style="butted", ss_overlap=12.0) == (_partial("12.00"),)
    assert _warnings(ss_overlap=12.0) == ()


def test_stays_cross_warned():
    """FR-5a: overlap 16 gives spacing 12.6, so the 16 mm stays cross by 3.40 mm at the top:
    warning (b). Capped, and at full overlap, there is no warning (a)."""
    assert _warnings(ss_overlap=16.0) == (_cross("3.40"),)


def test_butted_open_past_the_far_side_warned():
    """FR-5a: warning (a) counts the overlap on either side of the tube. Butted at overlap 30
    on the default diamond, each 16 mm stay passes the 28.6 mm seat tube's far side and
    keeps only 28.6 + 16 - 30 = 14.60 mm inside it: (a) quoting 14.60, then (b), the stays
    crossing by 2 x 30 - 28.6 = 31.40 mm. At 16 and at 28.6 the whole stay is inside the
    tube: (b) only, crossing by 3.40 and 28.60 mm."""
    assert _warnings(ss_top_style="butted", ss_overlap=30.0) == (_partial("14.60"),
                                                                  _cross("31.40"))
    assert _warnings(ss_top_style="butted", ss_overlap=16.0) == (_cross("3.40"),)
    assert _warnings(ss_top_style="butted", ss_overlap=28.6) == (_cross("28.60"),)


def test_both_stay_top_warnings_in_order():
    """FR-5a: butted at overlap 15 (spacing 14.6) is both: (a) by only 15.00 mm, then (b)
    crossing by 1.40 mm."""
    assert _warnings(ss_top_style="butted", ss_overlap=15.0) == (_partial("15.00"),
                                                                  _cross("1.40"))


def test_all_three_warnings_in_order():
    """FR-5, FR-5a: with the chainstays overhanging too (HW-1, inset -2.98) the warnings come
    in the order chainstay overhang, (a), (b)."""
    frame, problems = check(dict(HW1["values"], ss_top_style="butted", ss_overlap=15.0))
    assert problems == []
    assert frame.warnings == (HW_OVERHANG, _partial("15.00"), _cross("1.40"))


def test_hellenic_warning_names_top_tube():
    """FR-5a: on a Hellenic the stays join the top tube, so warning (a) says "top tube"."""
    assert _warnings(layout="hellenic", ss_top_style="butted", ss_overlap=12.0) == (
        _partial("12.00", "top tube"),)
