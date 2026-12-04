# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The dropout styles change nothing but the 3D model and page 3's dropout view (FR-11,
FR-13, FR-17, FR-19, FR-28): the numbers, their text and the warnings, pages 1 and 2, the
Side SVG, and the rear plan and true-length views are the same with every rear and front
style. The front style is not drawn at all, so a front-only change leaves the whole PDF
and both SVGs as they were.
"""

import itertools
import json
import re

import pdf_tools
import pytest
from dropout_frames import STRAIGHT_STAYS
from test_rear_page import views_of

from sabcad.design_io import to_json
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views, view_svg
from sabcad.dropouts import FRONT_STYLES, REAR_STYLES
from sabcad.numbers import numbers_text
from sabcad.params import defaults
from sabcad.validate import check

TODAY = "2026-12-03"
LAYOUTS = ("diamond", "hellenic")
PAIRS = [(rear, front) for rear, front in itertools.product(REAR_STYLES, FRONT_STYLES)]
CHANGED = [p for p in PAIRS if p != (REAR_STYLES[0], FRONT_STYLES[0])]
# The default stays taper (PRD 5.2), from where each stay physically ends: its tang end, or
# its node for the plate style. So the taper, and with it the stay's outline, moves with
# the plate style; every other style leaves it where it was. The invariances below hold for
# tapered stays against every style but the plate, and for straight stays against all.
STAYS = {"tapered": {}, "straight": STRAIGHT_STAYS}
CHANGED_BY_STAYS = [(stays, rear, front) for stays in STAYS for rear, front in CHANGED
                    if not (stays == "tapered" and rear == "plate")]
FRONT_ONLY = [(REAR_STYLES[0], front) for front in FRONT_STYLES[1:]]
_CACHE: dict = {}


def _made(layout, rear, front, stays="tapered"):
    """Everything the design produces that the style may not change, for the design with
    `layout` and the styles (cached); `stays` is "tapered" (the defaults) or "straight"."""
    key = (layout, rear, front, stays)
    if key not in _CACHE:
        v = dict(defaults(), layout=layout, design_name=layout, rear_dropout=rear,
                 front_dropout=front, **STAYS[stays])
        frame, problems = check(v)
        assert not problems, problems
        pdf = make_pdf(frame, v, TODAY)
        side = view_svg(side_view(frame, bb_shell_od=v["bb_shell_od"]), margin=25.0)
        _CACHE[key] = dict(v=v, frame=frame, pdf=pdf, side=side, text=numbers_text(frame, []))
    return _CACHE[key]


def _views(layout, rear, front, stays="tapered"):
    """The rear views of the design, and the Rear SVG made from them."""
    made = _made(layout, rear, front, stays)
    views = views_of(made["frame"], made["v"])
    return views, view_svg(combine_views(views), margin=25.0)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("stays, rear, front", CHANGED_BY_STAYS)
def test_style_changes_no_number_page_one_or_two(layout, stays, rear, front):
    """FR-11, FR-17, FR-18 (the style changes no number, warning, page 1 or 2, or Side
    SVG): against the defaults' styles, the derived numbers, their text and the warnings
    are equal; pages 1 and 2's content streams and sizes, and the Side SVG, are
    byte-identical."""
    base = _made(layout, "vertical_hanger", "vertical", stays)
    got = _made(layout, rear, front, stays)
    assert got["frame"].numbers == base["frame"].numbers
    assert got["text"] == base["text"]
    assert ([w.message for w in got["frame"].warnings]
            == [w.message for w in base["frame"].warnings])
    assert (pdf_tools.content_streams(got["pdf"])[:2]
            == pdf_tools.content_streams(base["pdf"])[:2])
    boxes = lambda pdf: re.findall(rb"/MediaBox \[[^\]]*\]", pdf)[:2]  # noqa: E731
    assert boxes(got["pdf"]) == boxes(base["pdf"])
    assert got["side"] == base["side"]


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("stays, rear, front", CHANGED_BY_STAYS)
def test_plan_and_true_length_views_unchanged(layout, stays, rear, front):
    """FR-19 (the plan and the true-length views are unchanged, item for item): with any
    style their items equal the defaults'; only the dropout view differs between rear
    styles."""
    base, _ = _views(layout, "vertical_hanger", "vertical", stays)
    got, _ = _views(layout, rear, front, stays)
    assert [v.name for v in got] == [v.name for v in base]
    assert [v.items for v in got[1:]] == [v.items for v in base[1:]]
    assert (got[0].items == base[0].items) == (rear == "vertical_hanger")


@pytest.mark.parametrize("layout", LAYOUTS)
def test_plate_style_moves_the_taper_start(layout):
    """PRD 5.2: with the default (tapered) stays the plate style, where the stays end at
    their nodes, draws them differently from the other styles; they and the numbers (FR-11)
    are otherwise as they were: the plan and true-length views differ, the numbers do not."""
    base, _ = _views(layout, "vertical_hanger", "vertical")
    plate, _ = _views(layout, "plate", "vertical")
    assert [v.items for v in plate[1:]] != [v.items for v in base[1:]]
    assert (_made(layout, "plate", "vertical")["frame"].numbers
            == _made(layout, "vertical_hanger", "vertical")["frame"].numbers)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("rear, front", FRONT_ONLY)
def test_front_style_changes_no_drawing(layout, rear, front):
    """FR-19 (the front dropout is not drawn): a change of the front style alone leaves the
    drawn pages of the PDF (1 to 3), and the Side and Rear SVGs, byte-identical. Page 4, the
    cut list, may differ: a plate front dropout ends the blades at their nodes (FR-35)."""
    base, got = _made(layout, rear, "vertical"), _made(layout, rear, front)
    assert (pdf_tools.content_streams(got["pdf"])[:3]
            == pdf_tools.content_streams(base["pdf"])[:3])
    assert got["side"] == base["side"]
    assert _views(layout, rear, front)[1] == _views(layout, rear, "vertical")[1]


@pytest.mark.parametrize("rear, front", CHANGED)
def test_saved_file_differs_only_in_the_style_keys(rear, front):
    """FR-13: the saved design of a styled design differs from the defaults' only in the
    style keys it was given."""
    base = json.loads(to_json(defaults()))
    got = json.loads(to_json(dict(defaults(), rear_dropout=rear, front_dropout=front)))
    assert got["format_version"] == base["format_version"]
    assert {k for k in base["values"] if base["values"][k] != got["values"][k]} <= {
        "rear_dropout", "front_dropout"}
    assert got["values"]["rear_dropout"] == rear
    assert got["values"]["front_dropout"] == front
