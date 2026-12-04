# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The layout sheet PDF (FR-17, FR-20): page 1 the overview (the side elevation fitted to
A4 at 1:N), page 2 the side elevation at 1:1, page 3 the rear triangle at 1:1, page 4 the
cut list (FR-35)."""

from dataclasses import replace

from sabcad import __version__
from sabcad.cutlist import HEADER, cells, cut_list
from sabcad.drawing.primitives import TEXT_SIZE, View
from sabcad.drawing.bends import bend_table_view
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.side import side_view
from sabcad.model import Frame
from sabcad.pdf.page import TitleBlock, cutlist_page, layout_page, overview_page
from sabcad.pdf.writer import render_pdf

# The note on pages 2 and 3 (FR-20): the stays are drawn to the axle centre.
STAY_NOTE = ("Stays are drawn centre to centre to the axle; cut them to fit the dropout "
             "(see the dropout view, page 3).")

# The note under the cut list on page 4 (FR-35), and its columns of numbers, right-aligned.
CUTLIST_NOTE = ("Lengths along the tube's centre line; no cutting allowance. Long point: the "
                "farthest point of a mitred end.")
CUTLIST_NUMBERS = {HEADER.index(h) for h in ("Qty", "C-C (mm)", "Cut length (mm)", "Twist (deg)")}

# The PDF's Helvetica (WinAnsi) has no arrow, so a tapered size's "→" is drawn as "->" (the
# CSV keeps the arrow).
CUTLIST_ARROW = "->"

# Title block labels for Frame.numbers (PRD 5.3), in display order. Lengths in mm.
NUMBER_LABELS = {
    "stack": "Stack",
    "reach": "Reach",
    "effective_top_tube": "Effective TT",
    "top_tube_slope": "TT slope (°)",
    "seat_tube_ctc": "Seat tube c-c",
    "down_tube_length": "Down tube length",
    "front_center": "Front centre",
    "wheelbase": "Wheelbase",
    "trail": "Trail",
    "bb_height": "BB height",
    "tube_length:top_tube": "Top tube length",
    "tube_length:seat_tube": "Seat tube length",
    "tube_length:head_tube": "Head tube length",
    # True 3D tube lengths; not the mid-plane CS and Fork dimensions on the drawing.
    "tube_length:chainstay_l": "Chainstay tube, true 3D",
    "cs_spacing_bb": "Chainstay spacing at BB",  # derived from cs_inset_bb (PRD 5.3, 5.4)
    "tube_length:seat_stay_l": "Seat stay tube, true 3D",
    "ss_spacing_top": "Seat stay spacing at top",  # derived from ss_overlap (FR-5a)
    "ss_overlap": "Seat stay overlap",  # the input, echoed (FR-5a)
    "tube_length:fork_blade_l": "Fork blade tube, true 3D",
    "tube_length:steerer": "Steerer length",
}
# Numbers that repeat another by definition, left out so each value is listed once: the
# down tube runs from the BB to the down tube/head tube joint, so its length is
# down_tube_length (PRD 5.3).
REPEATS = {"tube_length:down_tube": "down_tube_length"}
# Numbers dimensioned on a drawing, not listed: the seat stays' length to their tip is on
# page 3 only (FR-5a); and the stays' and blades' chord lengths (PRD 5.3), which equal their
# tube lengths until they bend, so no straight design lists them: a bent tube's chord is in the
# bend table of page 3 (sabcad.drawing.bends), beside its developed length, which the title
# block's tube length already is.
DRAWN_ONLY = ("seat_stay_tip", *(f"chord_length:{tube}_{side}"
                                 for tube in ("chainstay", "seat_stay", "fork_blade")
                                 for side in "lr"))


def title_numbers(numbers: dict[str, float]) -> dict[str, float]:
    """Every derived number, labelled, as the page's numbers table lists them. A right-side tube
    length is left out when it equals its left-side mirror (PRD 5.4), and so is a number
    in REPEATS or DRAWN_ONLY; a number without a label keeps its key as label."""
    out = {}
    for key, value in numbers.items():
        if key in REPEATS or key in DRAWN_ONLY:
            continue
        mirror = key.removesuffix("_r") + "_l"
        if key.endswith("_r") and abs(numbers.get(mirror, float("nan")) - value) < 1e-9:
            continue
        out[NUMBER_LABELS.get(key, key)] = value
    order = list(NUMBER_LABELS.values())
    return dict(sorted(out.items(), key=lambda kv: order.index(kv[0])
                       if kv[0] in order else len(order)))


def make_pdf(frame: Frame, values: dict, today: str) -> bytes:
    """The layout sheet for a solved frame: page 1 the overview, the side elevation drawn
    at 1:N to fit A4 (FR-17); page 2 the side elevation at 1:1; page 3 the rear triangle
    at 1:1 (plan and true-length stays); page 4 the cut list (FR-35); each with the title block, which carries the
    frame's design warnings (FR-5); pages 2 and 3 add the stay note (FR-20). Sizes the Frame does not carry (BB shell, O.L.D.,
    dropout thickness) come from the design's values. The 1:1 pages are laid out first,
    so a page too large for FR-21 is reported as such."""
    title = TitleBlock(
        design_name=values["design_name"],
        date=today,
        layout=frame.layout,
        version=__version__,
        numbers=title_numbers(frame.numbers),
        warnings=tuple(w.message for w in frame.warnings),
    )

    def side_at(text_size: float) -> View:
        return side_view(frame, bb_shell_od=values["bb_shell_od"], text_size=text_size)

    rear = rear_views(frame, rear_old=values["rear_old"],
                      dropout_thickness=values["dropout_thickness"],
                      bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"],
                      ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
                      rear_dropout=values["rear_dropout"])
    page_title = replace(title, notes=(STAY_NOTE,))  # a copy: page 1 keeps `title`
    side_page = layout_page([side_at(TEXT_SIZE)], page_title)
    table = bend_table_view(frame)  # sheet furniture: the PDF has it, the web page does not
    rear_page = layout_page([*rear, *([table] if table else [])], page_title, second_row(frame))
    rows = [[c.replace("→", CUTLIST_ARROW) for c in cells(row)] for row in cut_list(frame, values)]
    cutlist = cutlist_page(list(HEADER), rows, CUTLIST_NUMBERS, CUTLIST_NOTE, title)
    return render_pdf([overview_page(side_at, title), side_page, rear_page, cutlist])
