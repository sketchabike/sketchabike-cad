# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The page's only Python entry point (FR-28, FR-30, FR-32).

The worker writes a request JSON, runs `call(request_json, out_dir)`, then reads
`<out_dir>/reply.json` and any file the reply names. `call` never raises: any failure
is a reply {"id", "ok": false, "error": <traceback>}. reply.json is written last.
The one remaining limit: if reply.json itself cannot be written (out_dir cannot be
made or written), that exception propagates and the worker's evaluation reports it as a
traceback (FR-32).

Requests: {"op", "id", ...}
  update  {"values"}           -> {"numbers_text", "problems", "warnings", "notes", "side_svg",
                                   "chainstays_svg", "seatstays_svg"}
  pdf     {"values", "today"}  -> {"file"}  (PDF written to out_dir)
  stl     {"values"}           -> {"file"}  (STL written to out_dir)
  save    {"values"}           -> {"file"}  (design JSON written to out_dir)
  load    {"text"}             -> {"values"}
Invalid input gives {"ok": false, "problems": [...]}; update still answers ok, with
the problems and no drawings. An update's "warnings" are the frame's design warnings, as
their messages (FR-5): a warned design is valid, so it has its drawings; [] without a
frame. A design whose PDF page would be too large (FR-21) is a problem with the design
too, worded as the command line words it (FR-16). An update's "notes" are the cut-to-fit notes
(sabcad.dropouts.cut_notes, FR-20): [] for a design with problems.
"""

import json
import traceback
from pathlib import Path

from sabcad.cli import design_from_text
from sabcad.design_io import FORMAT_VERSION, to_json
from sabcad.cutlist import cut_list, cut_list_csv
from sabcad.drawing.compose import screen_margin, tab_views
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.svg import view_svg
from sabcad.dropouts import cut_notes
from sabcad.numbers import numbers_text
from sabcad.outputs import not_built
from sabcad.pdf.page import PageTooLarge
from sabcad.validate import Problem, safe_name

# The margin around each drawing on the page is sabcad.drawing.compose.screen_margin (FR-28): at
# least SCREEN_MARGIN, and enough for every label enlarged to 9 px at the whole-drawing view of
# a 1280 x 720 window. Screen only: the PDF's page margins are its own.
TABS = ("side", "chainstays", "seatstays")  # the drawing tabs, as sabcad.drawing.compose names them


def _checked(values):
    """(frame, values, problems) for incoming values, as the command line judges a file."""
    return design_from_text(json.dumps({"format_version": FORMAT_VERSION, "values": values}))


def _svgs(frame, values) -> dict[str, str]:
    """The drawing tabs' SVGs, keyed as the reply names them (FR-28)."""
    return {f"{tab}_svg": view_svg(view, margin=screen_margin(view))
            for tab, view in tab_views(frame, values).items()}


def _update(req, out):
    frame, values, problems = _checked(req["values"])
    text = numbers_text(frame, [Problem((), m) for m in problems])
    svgs = {f"{tab}_svg": None for tab in TABS}
    if not problems:
        svgs = _svgs(frame, values)
    warnings = [w.message for w in frame.warnings] if frame is not None else []
    notes = [] if problems else list(cut_notes(values))
    return {"ok": True, "numbers_text": text, "problems": problems, "warnings": warnings,
            "notes": notes, **svgs}


def _pdf(req, out):
    frame, values, problems = _checked(req["values"])
    if problems:
        return {"ok": False, "problems": problems}
    try:
        data = make_pdf(frame, values, req["today"])
    except PageTooLarge as err:
        return {"ok": False, "problems": [not_built("PDF", err)]}
    name = safe_name(values["design_name"]) + ".pdf"
    (out / name).write_bytes(data)
    return {"ok": True, "file": name}


def _stl(req, out):
    frame, values, problems = _checked(req["values"])
    if problems:
        return {"ok": False, "problems": problems}
    from sabcad_3d.solids import stl_bytes  # lazy: needs pythonscad (PRD 3)
    name = safe_name(values["design_name"]) + ".stl"
    (out / name).write_bytes(stl_bytes(frame, values, out))
    return {"ok": True, "file": name}


def _cutlist(req, out):
    frame, values, problems = _checked(req["values"])
    if problems:
        return {"ok": False, "problems": problems}
    name = safe_name(values["design_name"]) + "-cutlist.csv"
    (out / name).write_bytes(cut_list_csv(cut_list(frame, values)).encode("utf-8"))
    return {"ok": True, "file": name}


def _save(req, out):
    _, values, problems = _checked(req["values"])
    if problems:
        return {"ok": False, "problems": problems}
    name = safe_name(values["design_name"]) + ".sabcad.json"
    (out / name).write_bytes(to_json(values).encode("utf-8"))
    return {"ok": True, "file": name}


def _load(req, out):
    _, values, problems = design_from_text(req["text"])
    if problems:
        return {"ok": False, "problems": problems}
    return {"ok": True, "values": values}


OPS = {"update": _update, "pdf": _pdf, "stl": _stl, "cutlist": _cutlist, "save": _save, "load": _load}


def call(request_json: str, out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)  # if this fails, no reply can be written either
    req_id = None
    try:
        req = json.loads(request_json)
        req_id = req.get("id")
        reply = {"id": req_id, **OPS[req["op"]](req, out)}
    except BaseException:  # a SystemExit raised inside the engine must not kill the worker
        reply = {"id": req_id, "ok": False, "error": traceback.format_exc()}
    (out / "reply.json").write_text(json.dumps(reply), encoding="utf-8")
