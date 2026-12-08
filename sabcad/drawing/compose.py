# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which views each PDF page and each screen tab shows (PRD FR-17, FR-19, FR-28). Page 2, page 3
and the tabs (Side, Chainstays, Seat stays) are built from the same View items, so the screen shows
whole views and no page."""

import math
from dataclasses import replace

from sabcad.drawing.along import (ALONG_LABEL_SIZE, LABEL_MIN_PX, chainstay_along,
                                  seat_stay_along)

from sabcad.drawing.clearance import clear_labels
from sabcad.drawing.primitives import TEXT_SIZE, Marked, Text, View, text_box
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view, tire_arcs
from sabcad.drawing.svg import combine_views
from sabcad.model import Frame


# Between the views of a tab, more than page 3's 30 mm: labels enlarged on screen (FR-28) reach into
# the gap, and the browser's glyphs are not the core's estimate.
TAB_GAP = 60.0

# The screen's margin around a tab's drawing is at least this, in mm (FR-28).
SCREEN_MARGIN = 25.0
# The drawing pane of a 1280 x 720 window, in px, and the smallest height of a label on screen:
# the whole-drawing view the margin is made for (FR-28). The browsers give 854 x 411.6 (Chromium)
# and 854 x 410.4 (Firefox); the margin is made for 410, so it holds in both.
PANE = (854.0, 410.0)
# The browser's glyphs are wider than the core's estimate (a long label such as "Chord 486.4mm"
# measured up to 12 percent wider): the margin is made for labels this much larger.
LABEL_SLACK = 1.0
# The browser's glyph widths and rounding differ from the core's estimate by up to 0.1 mm here;
# a label is kept this far (mm) inside the margin.
HEADROOM = 0.5
_ITERATIONS = 60
_PLACED_FOR = 1e-5  # the Side tab's labels are placed for a scale within this (relative) of the tab's
SHOWN_TOLERANCE_PX = 0.02  # px: a label's centering is for a size this close to the one shown
_PASSES = 6  # re-layings of a tab's along view for its own label size (_settled)


def _sizes(values: dict) -> dict:
    """The design's sizes the Frame does not carry, as the chainstay view takes them."""
    return dict(rear_old=values["rear_old"], dropout_thickness=values["dropout_thickness"],
                bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"])


def _rear(frame: Frame, values: dict) -> list[View]:
    return rear_views(frame, rear_old=values["rear_old"],
                      dropout_thickness=values["dropout_thickness"],
                      ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
                      rear_dropout=values["rear_dropout"])


def page2_view(frame: Frame, values: dict) -> View:
    """Page 2 (FR-17): the side view with the rear tire's arcs, with the seat stays' and the
    chainstays' along-the-stay views beside it (FR-19a), each a marked group and each with the
    tire's section."""
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], tire=values, dropouts=values)
    seat = seat_stay_along(frame, side, tire=values, dropouts=values)
    chain = chainstay_along(frame, side, **_sizes(values), tire=values, dropouts=values)
    return View("side", side.items + [Marked("seatstayalong", seat.items),
                                      Marked("chainstayalong", chain.items)])


def page3_views(frame: Frame, values: dict) -> list[View]:
    """Page 3's drawn views (FR-19): [dropout_side, chainstay_true, seat_stay_true]; make_pdf adds
    the bend table, and puts `second_row(frame)` under the others."""
    return _rear(frame, values)


def tab_views(frame: Frame, values: dict) -> dict[str, View]:
    """The drawing tabs' views of `frame` (`values`: the design's, for the sizes the Frame does
    not carry), keyed "side", "chainstays", "seatstays":
    - side: the side view, with the seat stay view beside it;
    - chainstays: the dropout view, the chainstay view and the chainstays' true-length view,
      left to right;
    - seatstays: the seat stays' true-length view, the wrap's second row below it."""
    side = side_view(frame, bb_shell_od=values["bb_shell_od"], dropouts=values)
    rear = {v.name: v for v in _rear(frame, values)}
    # The arcs are broken behind every label as the screen enlarges it (FR-28, FR-18a), at the
    # tab's whole-drawing scale, `whole_view_scale(laid)`. That scale is taken from the tab with
    # the whole arcs in it. Breaking only removes pieces, and the margin comes from the labels
    # alone, so that tab's box holds the actual tab's box, and its scale is never larger than the
    # actual tab's. A label is enlarged on screen to LABEL_MIN_PX / scale mm, so no label is
    # larger on screen than the break assumed. Where the arcs stay inside the box, the two scales
    # are equal. The along view is laid out at that size too (_settled), so the tab as finally
    # laid out is the one whose scale breaks the arcs.
    whole = tire_arcs(frame, values, [])

    hint = [math.inf]  # the scale the last laying placed its labels for

    def lay_side(size: float, shown: float | None) -> View:
        """The Side tab with its along view's labels `size` mm tall and its dimension labels
        placed (clear_labels) for a scale the tab does not shrink below. Placing the labels
        changes the tab's box, so its scale, so the labels' size in mm: the scale of the placed
        tab, as a function of the scale it is placed for, has a fixed point that the passes
        approach from above, closer by a fixed ratio each pass. A label clear at one scale is
        clear at any larger one (its shown box only shrinks about its anchor, and 2 px are fewer
        mm), so a placement whose tab is not smaller than the scale it was made for is valid at
        the tab's scale: the passes stop there, and the last two or three scales, which fall
        geometrically, give the fixed point (Aitken) to place for a hair below it. Where the
        tab's scale jumps (a valid placement is followed by one for a larger scale that comes back
        below it) the search stops, and the valid placement made for the largest scale stands. It
        never raises: if the passes end with no valid placement, the one made for the smallest
        scale tried stands."""
        base = View("side", side.items + [whole, Marked(
            "seatstayalong", seat_stay_along(frame, side, tire=values, dropouts=values,
                                             label_size=size, shown_size=shown).items)])
        scale, seen, valid = min(whole_view_scale(base), hint[0]), [], None
        smallest = None  # the placement made for the smallest scale tried
        for _ in range(_PASSES):
            view = View("side", clear_labels(base.items, scale))
            if smallest is None or scale < smallest[1]:
                smallest = (view, scale)
            got = whole_view_scale(view)
            if got >= scale - 1e-9:
                if got <= scale * (1 + _PLACED_FOR):  # not placed for a much smaller scale
                    hint[0] = scale  # the scale it was placed for: a laying again starts there
                    return view
                if valid is None or scale > valid[1]:
                    valid = (view, scale)  # valid, only not near: kept if no placement is near
                seen = []
                scale = got  # placed for too small a scale: place again for the tab's
                continue
            if valid is not None:  # the tab's scale jumps here: the valid placement stands
                break
            seen = (seen + [scale])[-2:]
            scale = got
            if len(seen) == 2 and (curve := got - 2 * seen[1] + seen[0]) > 0:
                fixed = (seen[0] - (seen[1] - seen[0]) ** 2 / curve) * (1 - 1e-6)
                if fixed >= got / 2:  # a fixed point near the last scales only
                    scale = min(got, fixed)
        view, hint[0] = valid if valid is not None else smallest
        return view

    laid, scale = _settled("Side", lay_side)
    arcs = tire_arcs(frame, values, _texts(laid.items), LABEL_MIN_PX / scale)
    chain, _ = _settled("Chainstays", lambda size, shown: combine_views(
        [rear["dropout_side"],
         chainstay_along(frame, side, **_sizes(values), tire=values, dropouts=values,
                         label_size=size, shown_size=shown),
         rear["chainstay_true"]], gap=TAB_GAP))
    return {
        "side": View("side", laid.items[:len(side.items)] + [arcs, laid.items[-1]]),
        "chainstays": chain,
        "seatstays": combine_views([rear["seat_stay_true"]], below=second_row(frame),
                                   gap=TAB_GAP),
    }


def _settled(tab: str, lay) -> tuple[View, float]:
    """`lay(size, shown)`, the tab laid out with its along view's station labels `size` mm tall,
    at the size the screen shows them at, and its in-line labels centered on their lines for
    `shown` mm (the size the screen shows them at, None for the printed size), with its
    whole-drawing scale. Staggering the along view's rows (FR-28) can lower the scale and so
    enlarge the labels, so it is laid again at each new size, at most _PASSES times, until a
    laying's labels are laid out within SHOWN_TOLERANCE_PX (at its scale) of the sizes its own
    scale shows them at. A tab that has not settled by then, or whose laying repeats an earlier
    one (its sizes within SHOWN_TOLERANCE_PX of that laying's), is never an error: it shows,
    among the layings made for a shown size, the one whose labels were laid out no smaller than
    its own scale shows them, the least larger; if there is none, the last laying."""
    tol = SHOWN_TOLERANCE_PX
    size, shown = ALONG_LABEL_SIZE, None
    layings = []  # (view, scale, size, shown) of each laying
    for _ in range(_PASSES + 1):
        view = lay(size, shown)
        scale = whole_view_scale(view)
        want, want_shown = max(ALONG_LABEL_SIZE, LABEL_MIN_PX / scale), max(TEXT_SIZE, LABEL_MIN_PX / scale)
        if shown is not None:
            if abs(want - size) * scale <= tol and abs(want_shown - shown) * scale <= tol:
                return view, scale
            if any(s is not None and abs(size - z) * scale <= tol and abs(shown - s) * scale <= tol
                   for _, _, z, s in layings):
                layings.append((view, scale, size, shown))
                break
        layings.append((view, scale, size, shown))
        size, shown = want, want_shown
    larger = [(( z - max(ALONG_LABEL_SIZE, LABEL_MIN_PX / k)) * k, i)
              for i, (_, k, z, s) in enumerate(layings)
              if s is not None and z >= max(ALONG_LABEL_SIZE, LABEL_MIN_PX / k)]
    view, scale, _, _ = layings[min(larger)[1] if larger else -1]
    return view, scale


def _texts(items) -> list[Text]:
    out = []
    for item in items:
        if isinstance(item, Marked):
            out += _texts(item.items)
        elif isinstance(item, Text):
            out.append(item)
    return out


def whole_view_scale(view: View, pane: tuple[float, float] = PANE) -> float:
    """The pixels per mm of `view` at its whole-drawing view in a `pane` px drawing pane: its
    box and its screen margin (FR-28) fitted into the pane."""
    x0, y0, x1, y1 = view.bbox()
    margin = screen_margin(view, pane)
    return min(pane[0] / (x1 - x0 + 2 * margin), pane[1] / (y1 - y0 + 2 * margin))


def screen_margin(view: View, pane: tuple[float, float] = PANE) -> float:
    """The margin, in mm, around `view`'s bounding box on screen (FR-28): the smallest, never
    under SCREEN_MARGIN, that holds every label enlarged to LABEL_MIN_PX about its own anchor
    (as the page enlarges it) at the whole-drawing view of a `pane` px drawing pane. The view's
    scale depends on the margin, and a smaller scale enlarges the labels in mm, so the margin is
    found by iteration; a larger pane gives a larger scale and smaller labels, which still fit."""
    x0, y0, x1, y1 = view.bbox()
    texts = _texts(view.items)
    margin = SCREEN_MARGIN
    for _ in range(_ITERATIONS):
        k = min(pane[0] / (x1 - x0 + 2 * margin), pane[1] / (y1 - y0 + 2 * margin))
        need = SCREEN_MARGIN
        for t in texts:
            for x, y in text_box(replace(t, size=max(t.size, LABEL_SLACK * LABEL_MIN_PX / k))):
                need = max(need, x0 - x + HEADROOM, x - x1 + HEADROOM, y0 - y + HEADROOM,
                           y - y1 + HEADROOM)
        if need <= margin + 1e-9:
            break
        margin = need
    return margin
