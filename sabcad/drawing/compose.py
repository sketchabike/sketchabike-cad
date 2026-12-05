# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each screen tab shows (PRD FR-28): Side, Chainstays, Seat stays. Each is built
from the same View items as the PDF's pages, so the screen shows whole views and no page."""

from sabcad.drawing.along import chainstay_along, seat_stay_along
from sabcad.drawing.primitives import Marked, View
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views
from sabcad.model import Frame


# Between the views of a tab, more than page 3's 30 mm: labels enlarged on screen (FR-28) reach into
# the gap, and the browser's glyphs are not the core's estimate.
TAB_GAP = 60.0


def tab_views(frame: Frame, values: dict) -> dict[str, View]:
    """The drawing tabs' views of `frame` (`values`: the design's, for the sizes the Frame does
    not carry), keyed "side", "chainstays", "seatstays":
    - side: the side view, with the seat stay view beside it;
    - chainstays: the dropout view, the chainstay view and the chainstays' true-length view,
      left to right;
    - seatstays: the seat stays' true-length view, the wrap's second row below it."""
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    sizes = dict(rear_old=values["rear_old"], dropout_thickness=values["dropout_thickness"],
                 bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"])
    rear = {v.name: v for v in rear_views(
        frame, **sizes, ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
        rear_dropout=values["rear_dropout"])}
    seat = seat_stay_along(frame, side)
    return {
        "side": View("side", side.items + [Marked("seatstayalong", seat.items)]),
        "chainstays": combine_views([rear["dropout_side"], chainstay_along(frame, side, **sizes),
                                     rear["chainstay_true"]], gap=TAB_GAP),
        "seatstays": combine_views([rear["seat_stay_true"]], below=second_row(frame),
                                   gap=TAB_GAP),
    }
