# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""A drawing's items as plain data, to record a baseline and compare against it.

`dump(items)` is a list, one entry per item: [type, tag or style, fields...], the Marked groups
nested. Numbers keep every digit (JSON writes the shortest text that reads back exactly)."""

from sabcad.drawing.primitives import Arc, Circle, Line, Marked, Polyline, Text


def dump(items) -> list:
    out = []
    for it in items:
        match it:
            case Marked():
                out.append(["Marked", it.tag, dump(it.items)])
            case Line():
                out.append(["Line", it.style, list(it.a), list(it.b)])
            case Polyline():
                out.append(["Polyline", it.style, it.closed, [list(p) for p in it.points]])
            case Circle():
                out.append(["Circle", it.style, list(it.centre), it.r])
            case Arc():
                out.append(["Arc", it.style, list(it.centre), it.r, it.start_deg, it.end_deg])
            case Text():
                out.append(["Text", it.text, list(it.at), it.size, it.anchor, it.angle_deg])
            case _:
                raise TypeError(f"not a drawing primitive: {it!r}")
    return out
