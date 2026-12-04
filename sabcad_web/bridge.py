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
  update  {"values"}           -> {"numbers_text", "problems", "warnings", "side_svg",
                                   "rear_svg"}
  pdf     {"values", "today"}  -> {"file"}  (PDF written to out_dir)
  stl     {"values"}           -> {"file"}  (STL written to out_dir)
  save    {"values"}           -> {"file"}  (design JSON written to out_dir)
  load    {"text"}             -> {"values"}
Invalid input gives {"ok": false, "problems": [...]}; update still answers ok, with
the problems and no drawings. An update's "warnings" are the frame's design warnings, as
their messages (FR-5): a warned design is valid, so it has its drawings; [] without a
frame. A design whose PDF page would be too large (FR-21) is a problem with the design
too, worded as the command line words it (FR-16).
"""

import json
import traceback
from pathlib import Path

from sabcad.cli import design_from_text
from sabcad.design_io import FORMAT_VERSION, to_json
from sabcad.cutlist import cut_list, cut_list_csv
from sabcad.drawing.rear import rear_views, second_row
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.side import side_view
from sabcad.drawing.svg import combine_views, view_svg
from sabcad.numbers import numbers_text
from sabcad.outputs import not_built
from sabcad.pdf.page import PageTooLarge
from sabcad.validate import Problem, safe_name

# Around each drawing on the page (FR-28): room for labels enlarged to 9 px at Fit, in a
# 1280 x 720 window or larger. Screen only: the PDF's page margins are its own.
SCREEN_MARGIN = 25.0  # mm


def _checked(values):
    """(frame, values, problems) for incoming values, as the command line judges a file."""
    return design_from_text(json.dumps({"format_version": FORMAT_VERSION, "values": values}))


def _svgs(frame, values) -> tuple[str, str]:
    side = side_view(frame, bb_shell_od=values["bb_shell_od"])
    rear = rear_views(frame, rear_old=values["rear_old"],
                      dropout_thickness=values["dropout_thickness"],
                      bb_shell_od=values["bb_shell_od"], bb_shell_width=values["bb_shell_width"],
                      ss_top_style=values["ss_top_style"], ss_cap_angle=values["ss_cap_angle"],
                      rear_dropout=values["rear_dropout"])
    return (view_svg(side, margin=SCREEN_MARGIN),
            view_svg(combine_views(rear, below=second_row(frame)), margin=SCREEN_MARGIN))


def _update(req, out):
    frame, values, problems = _checked(req["values"])
    text = numbers_text(frame, [Problem((), m) for m in problems])
    side_svg = rear_svg = None
    if not problems:
        side_svg, rear_svg = _svgs(frame, values)
    warnings = [w.message for w in frame.warnings] if frame is not None else []
    return {"ok": True, "numbers_text": text, "problems": problems, "warnings": warnings,
            "side_svg": side_svg, "rear_svg": rear_svg}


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
