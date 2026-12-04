# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""SVG rendering of drawing views (FR-28), from the same View items the PDF draws.

Coordinates are the View's own (mm, y up). One group flips y with scale(1,-1); text is
flipped back per element so it reads upright, and turned text is rotated about its anchor.
Line widths and dashes are the PDF's.
"""

from xml.sax.saxutils import escape

from sabcad.drawing.primitives import (
    Arc,
    Circle,
    Line,
    Marked,
    Polyline,
    Text,
    View,
    arc_points,
    translate,
)
from sabcad.pdf.writer import DASHES_MM, WIDTHS_MM, _num


def _style(style: str) -> str:
    dash = DASHES_MM[style]
    attrs = f'stroke-width="{_num(WIDTHS_MM[style])}"'
    if dash:
        attrs += f' stroke-dasharray="{" ".join(_num(d) for d in dash)}"'
    return attrs


def _points(points) -> str:
    return " ".join(f"{_num(x)},{_num(y)}" for x, y in points)


def _element(item) -> str:
    match item:
        case Line():
            return (
                f'<line x1="{_num(item.a[0])}" y1="{_num(item.a[1])}" '
                f'x2="{_num(item.b[0])}" y2="{_num(item.b[1])}" {_style(item.style)}/>'
            )
        case Polyline():
            tag = "polygon" if item.closed else "polyline"
            return f'<{tag} points="{_points(item.points)}" {_style(item.style)}/>'
        case Circle():
            return (
                f'<circle cx="{_num(item.centre[0])}" cy="{_num(item.centre[1])}" '
                f'r="{_num(item.r)}" {_style(item.style)}/>'
            )
        case Arc():
            pts = arc_points(item.centre, item.r, item.start_deg, item.end_deg)
            return f'<polyline points="{_points(pts)}" {_style(item.style)}/>'
        case Text():
            x, y = _num(item.at[0]), _num(-item.at[1])  # in the text's flipped-back space
            # There y points down, so a turn counter-clockwise on the View is negative.
            turn = f" rotate({_num(-item.angle_deg)} {x} {y})" if item.angle_deg else ""
            return (
                f'<text x="{x}" y="{y}" '
                f'transform="scale(1,-1){turn}" font-size="{_num(item.size)}" '
                f'text-anchor="{item.anchor}" fill="#000" stroke="none">'
                f"{escape(item.text)}</text>"
            )
        case Marked():
            inner = "".join(_element(sub) for sub in item.items)
            return f'<g data-tag="{item.tag}">{inner}</g>'
    raise TypeError(f"not a drawing primitive: {item!r}")


def _require_items(view: View) -> None:
    if not view.items:
        raise ValueError(f"view {view.name} has no items")


def view_svg(view: View, margin: float = 10.0) -> str:
    """A complete <svg> element for the view; viewBox is its bbox plus `margin` (mm)."""
    _require_items(view)
    xmin, ymin, xmax, ymax = view.bbox()
    x0, y0 = xmin - margin, -(ymax + margin)  # screen y is the flipped model y
    w, h = xmax - xmin + 2 * margin, ymax - ymin + 2 * margin
    body = "".join(_element(item) for item in view.items)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{_num(x0)} {_num(y0)} {_num(w)} {_num(h)}" '
        f'font-family="Helvetica, Arial, sans-serif">'
        f'<g transform="scale(1,-1)" fill="none" stroke="#000" '
        f'stroke-linecap="butt" stroke-linejoin="miter">{body}</g></svg>'
    )


def combine_views(views: list[View], gap: float = 30.0, below: tuple[str, ...] = ()) -> View:
    """The views side by side, `gap` mm apart, all bottoms at y = 0; each is a Marked group.
    The views named in `below` make a second row under the others, `gap` mm lower (a view too
    long to sit beside the rest: a wrap-around seat stay's developed strip, sabcad.drawing.rear.
    second_row); the lower row has its bottoms at y = 0."""
    if not views:
        raise ValueError("no views to combine")
    rows = [[v for v in views if v.name not in below], [v for v in views if v.name in below]]
    rows = [r for r in rows if r]
    lift = 0.0
    items = []
    for row in reversed(rows):  # the lower row first
        cursor, top = 0.0, 0.0
        for view in row:
            _require_items(view)
            xmin, ymin, xmax, ymax = view.bbox()
            moved = [translate(i, cursor - xmin, lift - ymin) for i in view.items]
            tag = "".join(c for c in view.name if c.isalnum()) or "View"
            items.append(Marked(tag, moved))
            cursor += xmax - xmin + gap
            top = max(top, ymax - ymin)
        lift += top + gap
    return View("combined", items)
