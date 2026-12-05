# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Deterministic page layout (FR-17, FR-20, FR-21).

A 1:1 page, in mm with y up and the origin at the bottom-left corner:

    +--------------------------------------------------+
    |                 15 mm margin                     |
    |  [view 1] 15 mm [view 2] ...   (bottom-aligned)  |
    |                                                  |  <- content starts here
    |  5 mm clear strip                                |
    |  [title block frame, 45 mm or more, full width]  |
    |                 15 mm margin                     |
    +--------------------------------------------------+

Width  = max(views + gaps, title block's own minimum) + 2 x margin, rounded up.
Height = tallest view + 2 x margin + title block band, rounded up.

The title block is a band along the bottom (FR-21); its frame fills all but the band's top
5 mm, which stay empty so the lowest drawing item never touches the frame. Inside, text sits
on rows 6 mm apart:

    | design name   | ruler            | numbers   numbers   numbers |
    | date          |                  |   ...       ...       ...   |
    | layout        |                  |                             |
    | version       | print note       |                             |
    |               |                  |                             |
    | Warning: <message, wrapped to the block's width>               |
    | Warning: <message>                                             |
    | <note, on pages 2 and 3: wrapped like a warning, plain text>   |

The info and scale sections take five rows. The numbers fill at most three columns (a
fourth does not fit page 1's A4), so each column has as many rows as they need, six at
least. Under them, each design warning, "Warning: <message>" (FR-5), starts a row of its
own and wraps at word boundaries onto as many rows as it needs: warnings never widen the
block. Pages 2 and 3 add a plain note (FR-20) under the warnings, wrapped the same way and
never widening the block. Six rows make the minimum band, 50 mm; each row beyond them adds 6 mm.

Page 1, the overview (FR-17), is always landscape A4 instead: the side view drawn at
1:N, its text 3 mm on the paper, centered above the title block band, which takes the
drawing's room when it grows. In the title block a 100 mm scale bar drawn at 1:N takes the
place of the 1:1 ruler, and the heading "Overview - not to scale (1:N)" the place of the
print note; all its text is 3 mm, and a design name too long for it is shortened with "…".

Page 4, the cut list (FR-35), is landscape A4 too, in the same 3 mm text: the title block as
page 1's but for its scale section, the table above it, then the note. The table's
columns are as wide as their cells need or, when that is more than the page, as wide as the
longest word needs plus a share of what is left of the width; a cell wraps at its spaces
within its column. Text is never smaller than the title block's.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

from sabcad.drawing.primitives import (
    ELLIPSIS,
    TEXT_SIZE,
    Line,
    Marked,
    Polyline,
    Text,
    View,
    scale,
    text_width,
    translate,
)
from sabcad.model import warning_line

MARGIN = 15.0  # mm, all sides
MIN_TITLE_HEIGHT = 50.0  # mm, the title block band with MIN_ROWS rows (FR-21)
TITLE_ROW = 6.0  # mm, the title block's baseline pitch: the band grows by this per row
MIN_ROWS = 6  # rows in the minimum band
PRODUCT = "Sketch-A-Bike CAD"  # the product name: the title block's fourth line and the PDF info
NUMBER_COLUMNS = 3  # the most columns of numbers: a fourth does not fit page 1's A4
VIEW_GAP = 15.0  # mm between views
MAX_SIDE = 5000.0  # mm

NOTE = "Print at 100 % / actual size"
RULER_TAG = "ScaleRuler"
RULER_LENGTH = 100.0  # mm

# Page 1, the overview (FR-17).
A4_LANDSCAPE = (297.0, 210.0)  # mm
OVERVIEW_TEXT = 3.0  # mm on the paper, every text on the page
SCALE_BAR_TAG = "ScaleBar"
MAX_OVERVIEW_SCALE = 100  # the 1:N search stops here; a drawing that never fits is an error

# Title block internals (mm).
_CLEARANCE = 5.0  # top strip of the band kept empty, so content never touches
_PAD = 5.0  # inside the frame
_SECTION_GAP = 10.0  # between info, ruler and numbers sections
_COLUMN_GAP = 8.0
_LABEL_GAP = 3.0  # between a number's label and its value


class PageTooLarge(ValueError):
    """A page side would exceed MAX_SIDE (FR-21), or the overview fits no 1:N or its title
    block does not fit A4 (FR-17)."""


@dataclass(frozen=True)
class TitleBlock:
    design_name: str
    date: str
    layout: str
    version: str
    numbers: dict[str, float]
    warnings: tuple[str, ...] = ()  # design warning messages (FR-5)
    notes: tuple[str, ...] = ()  # plain note rows under the warnings, pages 2 and 3 (FR-20)


@dataclass(frozen=True)
class Page:
    width_mm: float
    height_mm: float
    items: list


def _round_up(mm: float) -> int:
    """Whole mm, ignoring float noise far below drawing precision."""
    return math.ceil(round(mm, 6))


# --- title block -----------------------------------------------------------------


def _info_lines(title: TitleBlock) -> list[str]:
    return [
        title.design_name,
        f"Date: {title.date}",
        f"Layout: {title.layout}",
        f"{PRODUCT} {title.version}",
    ]


def _wrap(text: str, room: float, size: float) -> list[str]:
    """`text` broken at its spaces into lines no wider than `room` at text `size`, each as
    full as the next word allows; `room` is the title block's width inside its padding.
    ValueError if there is no text (a programming error); PageTooLarge if one word alone is
    wider than the room."""
    if not text.strip():
        raise ValueError("a title block line to wrap has no text")
    lines: list[str] = []
    for word in text.split():
        if text_width(word, size) > room:
            raise PageTooLarge(f"the title block word {word!r} is {text_width(word, size):.0f} mm "
                               f"wide; the title block has {room:.0f} mm for text inside its "
                               f"padding")
        if lines and text_width(f"{lines[-1]} {word}", size) <= room:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines


def _warning_lines(title: TitleBlock, width: float, size: float) -> list[str]:
    """The warning rows of a block `width` wide: each warning's line (FR-5) on rows of its
    own, wrapped to the width inside the padding. ValueError for a warning with no text
    (a programming error), which would otherwise be a bare "Warning:" row."""
    rows = []
    for message in title.warnings:
        if not message.strip():
            raise ValueError(f"a design warning has no text: {title.warnings!r}")
        rows += _wrap(warning_line(message), width - 2 * _PAD, size)
    return rows


def _note_lines(title: TitleBlock, width: float, size: float) -> list[str]:
    """The note rows of a block `width` wide: each note, as it is, wrapped like a warning
    (no prefix). ValueError for a note with no text (a programming error)."""
    rows = []
    for note in title.notes:
        if not note.strip():
            raise ValueError(f"a title block note has no text: {title.notes!r}")
        rows += _wrap(note, width - 2 * _PAD, size)
    return rows


def _number_rows(numbers: dict[str, float]) -> int:
    """Rows per column of numbers: enough for NUMBER_COLUMNS columns, MIN_ROWS at least."""
    return max(MIN_ROWS, math.ceil(len(numbers) / NUMBER_COLUMNS))


def _number_columns(numbers: dict[str, float]) -> list[list[tuple[str, str]]]:
    rows = [(k, f"{v:.1f}") for k, v in numbers.items()]
    per_column = _number_rows(numbers)
    return [rows[i : i + per_column] for i in range(0, len(rows), per_column)]


def title_height(title: TitleBlock, width: float, size: float = TEXT_SIZE) -> float:
    """Height of the band of a title block `width` wide with text `size` (FR-21): the
    number rows, then the warning rows, then the note rows, MIN_TITLE_HEIGHT for MIN_ROWS
    rows and TITLE_ROW more for each row beyond them."""
    rows = (_number_rows(title.numbers) + len(_warning_lines(title, width, size))
            + len(_note_lines(title, width, size)))
    return MIN_TITLE_HEIGHT + TITLE_ROW * (rows - MIN_ROWS)


def _column_width(column: list[tuple[str, str]], size: float) -> float:
    label = max(text_width(k, size) for k, _ in column)
    value = max(text_width(v, size) for _, v in column)
    return label + _LABEL_GAP + value


def scale_bar_label(n: int) -> str:
    """The overview's scale bar label (FR-17)."""
    return f"100 mm at 1:{n}"


def overview_heading(n: int) -> str:
    """What the overview says about its scale (FR-17)."""
    return f"Overview - not to scale (1:{n})"


def _scale_width(bar: int | None, size: float) -> float:
    """Width of the title block's scale section: the 1:1 ruler and its note, or the scale
    bar at 1:`bar`, its label and the overview's heading."""
    if bar is None:
        # The "100 mm" label is centered on the ruler's end, so half of it overhangs.
        return max(RULER_LENGTH + text_width("100 mm", size) / 2, text_width(NOTE, size))
    return max(RULER_LENGTH / bar, text_width(scale_bar_label(bar), size),
               text_width(overview_heading(bar), size))


def _title_sections(title: TitleBlock, bar: int | None, size: float,
                    scale: bool = True) -> tuple[float, float, list[float]]:
    """Widths of the info, scale and numbers sections; the scale section of a block without
    one (`scale` False, page 4) is no width and has no gap after it."""
    info = max(text_width(s, size) for s in _info_lines(title))
    columns = [_column_width(c, size) for c in _number_columns(title.numbers)]
    return info, _scale_width(bar, size) if scale else -_SECTION_GAP, columns


def title_min_width(title: TitleBlock, bar: int | None = None,
                    size: float = TEXT_SIZE, scale: bool = True) -> float:
    """Narrowest title block that holds its content without overlap (arguments as for
    title_block_items). The warnings set no width: they wrap to the block's."""
    info, scale_w, columns = _title_sections(title, bar, size, scale)
    numbers = sum(columns) + _COLUMN_GAP * max(0, len(columns) - 1)
    return 2 * _PAD + info + _SECTION_GAP + scale_w + (_SECTION_GAP + numbers if columns else 0)


def _bar(x: float, y: float, length: float) -> list:
    """A bar `length` long with 11 ticks, 4 mm at its ends and 2 mm between; the bar first."""
    items = [Line((x, y), (x + length, y), "outline")]
    for i in range(11):
        tick = 4.0 if i in (0, 10) else 2.0
        at = x + length * i / 10
        items.append(Line((at, y), (at, y + tick), "outline"))
    return items


def _ruler(x: float, y: float, size: float) -> Marked:
    """100 mm scale-check ruler with 10 mm ticks; its first item is the ruler line."""
    items = _bar(x, y, RULER_LENGTH)
    items.append(Text((x, y - 5), "0", size=size, anchor="middle"))
    items.append(Text((x + RULER_LENGTH, y - 5), "100 mm", size=size, anchor="middle"))
    return Marked(RULER_TAG, items)


def _scale_bar(x: float, y: float, n: int, size: float) -> Marked:
    """The ruler drawn at 1:n and labeled "100 mm at 1:n" (FR-17); its first item is the
    bar."""
    items = _bar(x, y, RULER_LENGTH / n)
    items.append(Text((x, y - 5), scale_bar_label(n), size=size))
    return Marked(SCALE_BAR_TAG, items)


def title_block_items(title: TitleBlock, x0: float, y0: float, width: float,
                      bar: int | None = None, size: float = TEXT_SIZE,
                      scale: bool = True) -> list:
    """Frame, info, scale section, numbers and warning rows for a title block at (x0, y0),
    `width` wide, its text `size` mm, in a band title_height tall. The scale section is the
    1:1 ruler and print note (FR-20), or, given `bar`, the scale bar at 1:`bar` and the
    overview's heading in the note's place (FR-17). The warning rows (FR-5) come under the
    number rows, across the block, and the note rows last, in the same plain text. Without
    `scale` (page 4) there is no scale section: the numbers follow the info."""
    top = y0 + title_height(title, width, size) - _CLEARANCE  # frame top
    corners = [(x0, y0), (x0 + width, y0), (x0 + width, top), (x0, top)]
    items: list = [Polyline(corners, "outline", closed=True)]
    first = top - _PAD - size  # first baseline: one text height below the padding

    x = x0 + _PAD
    for i, line in enumerate(_info_lines(title)):
        items.append(Text((x, first - i * TITLE_ROW), line, size=size))
    under = first - _number_rows(title.numbers) * TITLE_ROW  # the first warning row
    warning_rows = _warning_lines(title, width, size)
    for i, line in enumerate(warning_rows + _note_lines(title, width, size)):
        items.append(Text((x, under - i * TITLE_ROW), line, size=size))
    info, scale_w, columns = _title_sections(title, bar, size, scale)

    x += info + _SECTION_GAP
    if scale and bar is None:
        items.append(_ruler(x, first - 8.0, size))
        items.append(Text((x, first - 4 * TITLE_ROW), NOTE, size=size))
    elif scale:
        items.append(_scale_bar(x, first - 8.0, bar, size))
        items.append(Text((x, first - 4 * TITLE_ROW), overview_heading(bar), size=size))

    x += scale_w + _SECTION_GAP
    for column, col_width in zip(_number_columns(title.numbers), columns):
        for i, (label, value) in enumerate(column):
            y = first - i * TITLE_ROW
            items.append(Text((x, y), label, size=size))
            items.append(Text((x + col_width, y), value, size=size, anchor="end"))
        x += col_width + _COLUMN_GAP
    return items


# --- 1:1 page --------------------------------------------------------------------


def layout_page(views: list[View], title: TitleBlock, below: tuple[str, ...] = ()) -> Page:
    """Place views left to right above the title block; size the page (FR-21). The views named
    in `below` make a second row under the others, VIEW_GAP lower."""
    if not views:
        raise ValueError("a page needs at least one view")
    rows = [[v for v in views if v.name not in below], [v for v in views if v.name in below]]
    rows = [r for r in rows if r]
    sizes = [[v.bbox() for v in row] for row in rows]
    content_w = max(sum(b[2] - b[0] for b in row) + VIEW_GAP * (len(row) - 1) for row in sizes)
    content_h = (sum(max(b[3] - b[1] for b in row) for row in sizes)
                 + VIEW_GAP * (len(rows) - 1))

    width = _round_up(max(content_w, title_min_width(title)) + 2 * MARGIN)
    band = title_height(title, width - 2 * MARGIN)
    height = _round_up(content_h + 2 * MARGIN + band)
    if width > MAX_SIDE or height > MAX_SIDE:
        raise PageTooLarge(
            f"page would be {width} x {height} mm; the limit is {MAX_SIDE:g} mm per side"
        )

    items = title_block_items(title, MARGIN, MARGIN, width - 2 * MARGIN)
    base = MARGIN + band
    for row, boxes in zip(reversed(rows), reversed(sizes)):  # the lower row first
        x = MARGIN
        for view, (xmin, ymin, xmax, _) in zip(row, boxes):
            items += [translate(i, x - xmin, base - ymin) for i in view.items]
            x += xmax - xmin + VIEW_GAP
        base += max(b[3] - b[1] for b in boxes) + VIEW_GAP
    return Page(width, height, items)


# --- page 1, the overview (FR-17) ------------------------------------------------


def overview_view(view_at: Callable[[float], View], n: int) -> View:
    """The drawing at 1:n. `view_at(size)` lays the drawing out for text `size` mm tall
    in its own units; laid out for OVERVIEW_TEXT x n and scaled by 1/n, its text is
    OVERVIEW_TEXT tall on the paper and its labels are placed for that size."""
    view = view_at(OVERVIEW_TEXT * n)
    return View(view.name, [scale(i, 1 / n) for i in view.items])


def shortened_title(title: TitleBlock, bar: int | None, size: float, width: float,
                    scale: bool = True) -> TitleBlock:
    """The title block with its design name cut, and ended with "…", just enough for the
    block (scale bar at 1:`bar`, or none, text `size`) to fit `width` (FR-17); unchanged if it
    fits. PageTooLarge if even a name of "…" alone does not fit."""
    if title_min_width(title, bar, size, scale) <= width:
        return title
    name = title.design_name
    for end in range(len(name) - 1, -1, -1):
        shorter = replace(title, design_name=name[:end].rstrip() + ELLIPSIS)
        if title_min_width(shorter, bar, size, scale) <= width:
            return shorter
    raise PageTooLarge(f"the overview's title block does not fit an A4 page "
                       f"({title_min_width(replace(title, design_name=ELLIPSIS), bar, size, scale):.0f}"
                       f" mm wide; the page has {width:g} mm)")


def overview_page(view_at: Callable[[float], View], title: TitleBlock) -> Page:
    """Page 1 (FR-17), always landscape A4: the drawing at 1:N, N the smallest whole number
    at which it fits inside the margins and above the title block band, centered there; a
    band grown by extra rows (FR-21) leaves the drawing less room. The title block has the
    scale bar at 1:N and the heading "Overview - not to scale (1:N)"; all text is
    OVERVIEW_TEXT. A design name too long for the title block is shortened with "…"
    (shortened_title), on this page only.

    PageTooLarge if the band leaves no room for the drawing, the drawing fits at no N up to
    MAX_OVERVIEW_SCALE, or the title block does not fit even with the name shortened."""
    width, height = A4_LANDSCAPE
    area_w = width - 2 * MARGIN
    band = title_height(title, area_w, OVERVIEW_TEXT)
    area_h = height - 2 * MARGIN - band
    if area_h <= 0:
        raise PageTooLarge(f"the overview's title block band is {band:g} mm high; an A4 page "
                           f"has {height - 2 * MARGIN:g} mm inside its margins")
    for n in range(1, MAX_OVERVIEW_SCALE + 1):
        view = overview_view(view_at, n)
        xmin, ymin, xmax, ymax = view.bbox()
        if xmax - xmin <= area_w and ymax - ymin <= area_h:
            break
    else:
        raise PageTooLarge(f"the overview does not fit an A4 page even at "
                           f"1:{MAX_OVERVIEW_SCALE}")

    shown = shortened_title(title, n, OVERVIEW_TEXT, area_w)
    items = title_block_items(shown, MARGIN, MARGIN, area_w, n, OVERVIEW_TEXT)
    dx = MARGIN + (area_w - (xmax - xmin)) / 2 - xmin
    dy = MARGIN + band + (area_h - (ymax - ymin)) / 2 - ymin
    items += [translate(i, dx, dy) for i in view.items]
    return Page(width, height, items)


# --- page 4, the cut list (FR-35) ------------------------------------------------

CUTLIST_GAP = 3.0  # mm between table columns
CUTLIST_PAD = 1.2  # mm above and below a row's text
CUTLIST_LEAD = 1.35  # a wrapped cell's baseline pitch, in text heights
CUTLIST_NOTE_GAP = 4.0  # mm between the table's last rule and the note


def _column_widths(columns: list[list[str]], room: float, size: float) -> list[float]:
    """The width of each column of cells within `room` (the table's width less the gaps):
    its widest cell, when all of them fit; else its longest word and a share of what is left
    in proportion to what its widest cell needs beyond that. PageTooLarge if even the
    longest words do not fit."""
    want = [max(text_width(c, size) for c in col) for col in columns]
    least = [max(text_width(w, size) for c in col for w in c.split()) for col in columns]
    if sum(want) <= room:
        return want
    spare = room - sum(least)
    if spare < 0:
        raise PageTooLarge(f"the cut list's longest words need {sum(least):.0f} mm and the "
                           f"table has {room:.0f} mm")
    more = sum(w - m for w, m in zip(want, least))
    return [m + spare * (w - m) / more for w, m in zip(want, least)]


def cutlist_page(header: list[str], rows: list[list[str]], right: set[int], note: str,
                 title: TitleBlock) -> Page:
    """Page 4 (FR-35), always landscape A4: the title block at the bottom, the table of
    `rows` under the `header` (columns in `right` right-aligned, the others left-aligned) and
    the `note` under it, all text OVERVIEW_TEXT. PageTooLarge if the title block, the table
    or the note leaves no room."""
    width, height = A4_LANDSCAPE
    area_w = width - 2 * MARGIN
    size = OVERVIEW_TEXT
    band = title_height(title, area_w, size)
    shown = shortened_title(title, None, size, area_w, scale=False)
    items = title_block_items(shown, MARGIN, MARGIN, area_w, None, size, scale=False)

    table = [header, *rows]
    room = area_w - CUTLIST_GAP * (len(header) - 1)
    widths = _column_widths([list(col) for col in zip(*table)], room, size)
    lefts = [MARGIN]
    for w in widths[:-1]:
        lefts.append(lefts[-1] + w + CUTLIST_GAP)

    def rule(y: float, style: str) -> Line:
        return Line((MARGIN, y), (MARGIN + area_w, y), style)

    lead = CUTLIST_LEAD * size
    y = height - MARGIN
    items.append(rule(y, "outline"))
    for i, cells in enumerate(table):
        lines = [_wrap(c, w + 1e-6, size) for c, w in zip(cells, widths)]
        for col, (x, w, wrapped) in enumerate(zip(lefts, widths, lines)):
            for k, text in enumerate(wrapped):
                base = y - CUTLIST_PAD - size - k * lead
                items.append(Text((x + w, base), text, size=size, anchor="end") if col in right
                             else Text((x, base), text, size=size))
        y -= 2 * CUTLIST_PAD + size + (max(len(c) for c in lines) - 1) * lead
        items.append(rule(y, "outline" if i in (0, len(table) - 1) else "dim"))
    for k, text in enumerate(_wrap(note, area_w, size)):
        base = y - CUTLIST_NOTE_GAP - size - k * lead
        items.append(Text((MARGIN, base), text, size=size))
    floor = MARGIN + band  # the band's top 5 mm are kept empty
    if base - 0.3 * size < floor:
        raise PageTooLarge(f"the cut list does not fit an A4 page: its note ends "
                           f"{floor - base + 0.3 * size:.0f} mm into the title block")
    return Page(width, height, items)
