# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""What the dropout styles change (FR-11, FR-13, FR-17, FR-18, FR-19, FR-28): the 3D model, the
dropouts and the stays' and blades' ends in the drawings (FR-18, FR-19), and nothing else. The
numbers, their text and the warnings are the same with every rear and front style; so is every
other group of the Side view, labels and dimensions included; page 3's views change only by the
rear style (the dropout view, and the stays' ends for `plate`), and a front style alone leaves
page 3 as it was.
"""

import itertools
import json

import pdf_tools
import pytest
from dropout_frames import STRAIGHT_STAYS
from test_rear_page import views_of

from sabcad.design_io import to_json
from sabcad.drawing.primitives import Marked, Polyline
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views, view_svg
from sabcad.dropouts import CUT_TO_FIT, FRONT_STYLES, REAR_STYLES
from sabcad.numbers import numbers_text
from sabcad.params import defaults
from sabcad.validate import check

TODAY = "2026-12-03"
LAYOUTS = ("diamond", "hellenic")
# The library styles: `cut_to_fit` draws and builds no dropout at all, so it is not one of the
# styles whose dropouts these invariances compare (tests/test_cut_to_fit.py covers it).
REAR_STYLES = tuple(s for s in REAR_STYLES if s != CUT_TO_FIT)
FRONT_STYLES = tuple(s for s in FRONT_STYLES if s != CUT_TO_FIT)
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
        side = view_svg(side_view(frame, bb_shell_od=v["bb_shell_od"], dropouts=v), margin=25.0)
        _CACHE[key] = dict(v=v, frame=frame, pdf=pdf, side=side, text=numbers_text(frame, []))
    return _CACHE[key]


def _views(layout, rear, front, stays="tapered"):
    """The rear views of the design, and the Rear SVG made from them."""
    made = _made(layout, rear, front, stays)
    views = views_of(made["frame"], made["v"])
    return views, view_svg(combine_views(views), margin=25.0)


# What a style may change in the Side view: the dropouts, and where a stay or blade ends.
STYLED = ("OutlineDropoutRear", "OutlineDropoutFront", "OutlineChainstay", "OutlineSeatStay",
          "OutlineForkBlade")


def _corners(item):
    """A center line's corners: a bent tube's polyline is sampled at every profile mark, and
    where a taper ends depends on the style, so the vertices between the corners may differ
    while the line is the same."""
    if not isinstance(item, Polyline):
        return item
    pts = [item.points[0]]
    for p, q in zip(item.points[1:], item.points[2:] + (None,)):
        if q is None or abs((p[0] - pts[-1][0]) * (q[1] - p[1])
                            - (p[1] - pts[-1][1]) * (q[0] - p[0])) > 1e-9:
            pts.append(p)
    return Polyline(tuple(pts), item.style, item.closed)


def _side_groups(layout, rear, front, stays):
    """The Side view's items by group, with the tire and the dropouts as the design draws them
    (a center line by its corners)."""
    made = _made(layout, rear, front, stays)
    view = side_view(made["frame"], bb_shell_od=made["v"]["bb_shell_od"], tire=made["v"],
                     dropouts=made["v"])
    return {i.tag: tuple(map(_corners, i.items)) if i.tag.startswith("Center") else i.items
            for i in view.items if isinstance(i, Marked)}


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("stays, rear, front", CHANGED_BY_STAYS + [
    ("tapered", "plate", front) for front in FRONT_STYLES])
def test_style_changes_no_number_and_no_other_group(layout, stays, rear, front):
    """FR-11, FR-18: against the defaults' styles, the derived numbers, their text and the
    warnings are equal, and so is every group of the Side view but the dropouts and the stays'
    and blades' outlines: the center lines, the axle marks, every dimension and label, the tire
    stand where they stood."""
    base = _made(layout, "vertical_hanger", "vertical", stays)
    got = _made(layout, rear, front, stays)
    assert got["frame"].numbers == base["frame"].numbers
    assert got["text"] == base["text"]
    assert ([w.message for w in got["frame"].warnings]
            == [w.message for w in base["frame"].warnings])
    a = _side_groups(layout, "vertical_hanger", "vertical", stays)
    b = _side_groups(layout, rear, front, stays)
    assert a.keys() == b.keys()
    assert {t for t in a if a[t] != b[t] and t not in STYLED} == set()


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("stays, rear, front", [c for c in CHANGED_BY_STAYS if c[1] != "plate"])
def test_rear_views_unchanged(layout, stays, rear, front):
    """FR-19 (the true-length views are unchanged by a style that keeps the tang): with any
    style but the plate their items equal the defaults'; only the dropout view differs between
    rear styles. (`plate` ends the stays at their nodes: test_plate_style_moves_the_ends.)"""
    base, _ = _views(layout, "vertical_hanger", "vertical", stays)
    got, _ = _views(layout, rear, front, stays)
    assert [v.name for v in got] == [v.name for v in base]
    assert [v.items for v in got[1:]] == [v.items for v in base[1:]]
    assert (got[0].items == base[0].items) == (rear == "vertical_hanger")


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("stays", STAYS)
def test_plate_style_moves_the_ends(layout, stays):
    """PRD 5.2, FR-19: the plate style, where the stays end at their nodes, draws them
    differently from the other styles (the outline begins there, and a tapered stay's taper
    starts there); the numbers (FR-11) are as they were: the rear views differ, the numbers
    do not."""
    base, _ = _views(layout, "vertical_hanger", "vertical", stays)
    plate, _ = _views(layout, "plate", "vertical", stays)
    assert [v.items for v in plate[1:]] != [v.items for v in base[1:]]
    assert (_made(layout, "plate", "vertical", stays)["frame"].numbers
            == _made(layout, "vertical_hanger", "vertical", stays)["frame"].numbers)


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("rear, front", FRONT_ONLY)
def test_front_style_changes_only_the_front(layout, rear, front):
    """FR-18, FR-19: a change of the front style alone leaves page 3 of the PDF, and the Rear
    SVG, byte-identical (the front is in the Side view only), and the numbers; the Side SVG
    differs (the front dropout is drawn). Page 4, the cut list, may differ: a plate front
    dropout ends the blades at their nodes (FR-35)."""
    base, got = _made(layout, rear, "vertical"), _made(layout, rear, front)
    assert got["frame"].numbers == base["frame"].numbers
    assert (pdf_tools.content_streams(got["pdf"])[2]
            == pdf_tools.content_streams(base["pdf"])[2])
    assert got["side"] != base["side"]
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
