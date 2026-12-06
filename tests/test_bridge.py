# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The web bridge: FR-28 (live numbers and drawings), FR-30 (downloads and loading),
FR-32 (internal errors reported, never raised)."""

import json

import pdf_tools
import pytest

from sabcad.cli import design_from_text
from sabcad.design_io import FORMAT_VERSION, to_json
from sabcad.drawing.compose import SCREEN_MARGIN, screen_margin, tab_views
from sabcad.drawing.sheet import make_pdf
from sabcad.drawing.svg import view_svg
from sabcad.model import warning_line
from sabcad.params import defaults
from straight import straight_defaults
from sabcad.validate import Problem, check, safe_name
from sabcad.numbers import INVALID_HEADING, numbers_text
from sabcad_web.bridge import call
from test_cli import EVERY_FAULT, HUGE


TABS = ("side", "chainstays", "seatstays")  # FR-28: the drawing tabs, in order
NO_SVGS = {f"{tab}_svg": None for tab in TABS}

DEFAULT_NUMBERS = """\
Stack (mm): 549.9
Reach (mm): 390.8
Effective TT (mm): 558.9
TT slope (deg): 3.5
Seat tube c-c (mm): 520.0
Down tube length (mm): 615.4
Front center (mm): 598.1
Wheelbase (mm): 1008.1
Trail (mm): 63.2
BB height (mm): 270.0
Top tube length (mm): 550.0
Seat tube length (mm): 540.0
Head tube length (mm): 140.0
Chainstay tube, true 3D (mm): 423.0
Chainstay spacing at BB (mm): 40.1
Seat stay tube, true 3D (mm): 486.4
Seat stay spacing at top (mm): 28.6
Seat stay overlap (mm): 8.0
Fork blade tube, true 3D (mm): 370.4
Steerer length (mm): 182.0"""


def run(tmp_path, **req):
    call(json.dumps({"id": 7, **req}), str(tmp_path))
    return json.loads((tmp_path / "reply.json").read_text())


def test_update_defaults_numbers(tmp_path):
    """FR-28: the numbers text for the defaults is the literal text below; the drawings
    are the core's."""
    v = straight_defaults()
    frame, problems = check(v)
    reply = run(tmp_path, op="update", values=v)
    assert reply["id"] == 7 and reply["ok"] is True
    assert reply["numbers_text"] == DEFAULT_NUMBERS
    assert reply["problems"] == []
    assert "rear_svg" not in reply
    for tab, view in tab_views(frame, v).items():
        assert reply[f"{tab}_svg"] == view_svg(view, margin=screen_margin(view)), tab


@pytest.mark.parametrize("base", [defaults, straight_defaults])
def test_screen_margin(tmp_path, base):
    """FR-28: the page's drawings have a margin around the drawing (the PDF's margins are
    separate): each viewBox is its view's bounding box grown on every side by screen_margin, the
    smallest margin, at least 25 mm, that holds every label enlarged to 9 px at the whole view."""
    import xml.etree.ElementTree as ET
    assert SCREEN_MARGIN == 25.0
    v = base()
    frame, _ = check(v)
    reply = run(tmp_path, op="update", values=v)
    for tab, view in tab_views(frame, v).items():
        xmin, ymin, xmax, ymax = view.bbox()
        m = screen_margin(view)
        assert m >= 25.0
        box = [float(n) for n in ET.fromstring(reply[f"{tab}_svg"]).get("viewBox").split()]
        assert box == pytest.approx([xmin - m, -(ymax + m), xmax - xmin + 2 * m,
                                     ymax - ymin + 2 * m], abs=1e-4), tab


def test_update_rear_uses_the_values_given(tmp_path):
    """FR-28: the stay drawings' arguments come from the values, not the defaults (FR-5a: the
    seat stay top's cap angle among them)."""
    v = {**straight_defaults(), "rear_old": 142, "dropout_thickness": 8, "bb_shell_width": 73,
         "seat_stay_offset": 40,
         "cs_spacing_dropout": 150, "ss_spacing_dropout": 148, "cs_inset_bb": -1.5,
         "ss_overlap": 6.3,  # FR-5a: spacing at the top 28.6 + 16 - 2 x 6.3 = 32
         "ss_cap_angle": 12.5}
    frame, problems = check(v)
    assert not problems
    reply = run(tmp_path, op="update", values=v)
    again = run(tmp_path, op="update", values=straight_defaults())
    for tab, view in tab_views(frame, v).items():
        assert reply[f"{tab}_svg"] == view_svg(view, margin=screen_margin(view)), tab
        assert reply[f"{tab}_svg"] != again[f"{tab}_svg"], tab


def test_update_invalid(tmp_path):
    """FR-28, FR-5: a range fault is reported in the validator's wording; no drawings."""
    v = {**straight_defaults(), "head_angle": 95}
    reply = run(tmp_path, op="update", values=v)
    assert reply["problems"] == [p.message for p in check(v)[1]] != []
    assert reply["numbers_text"] == numbers_text(None, check(v)[1])
    assert reply["numbers_text"].startswith(INVALID_HEADING)
    assert {k: reply[k] for k in NO_SVGS} == NO_SVGS


def test_update_raw_text_number(tmp_path):
    """FR-28: text sent for a number field gets design_from_text's type problem."""
    v = {**straight_defaults(), "seat_angle": "abc"}
    expected = design_from_text(json.dumps({"format_version": FORMAT_VERSION, "values": v}))[2]
    assert expected and "seat_angle" in expected[0]
    reply = run(tmp_path, op="update", values=v)
    assert reply["problems"] == expected and reply["side_svg"] is None


def test_update_decimal_only_fault(tmp_path):
    """FR-28, FR-15b: a three-decimal value alone is reported, in the update reply."""
    v = {**straight_defaults(), "seat_angle": 73.125}
    expected = design_from_text(json.dumps({"format_version": FORMAT_VERSION, "values": v}))[2]
    assert len(expected) == 1 and "more than two decimals" in expected[0]
    reply = run(tmp_path, op="update", values=v)
    assert reply["problems"] == expected
    assert reply["numbers_text"] == numbers_text(None, [Problem((), m) for m in expected])
    assert {k: reply[k] for k in NO_SVGS} == NO_SVGS


def test_update_every_fault(tmp_path):
    """FR-28, FR-5, FR-15b: range, cross-field and decimal problems come together."""
    reply = run(tmp_path, op="update", values={**straight_defaults(), **EVERY_FAULT})
    assert len(reply["problems"]) == 3


OVERHANG = "Chainstays overhang the BB shell faces by 3.27 mm (cs_inset_bb)."


@pytest.mark.parametrize("change, warnings", [
    ({"cs_inset_bb": -3.27}, [OVERHANG]),
    ({}, []),
    ({"cs_inset_bb": -3.27, "head_angle": 95}, []),
], ids=["overhang", "defaults", "invalid"])
def test_update_carries_warnings(tmp_path, change, warnings):
    """FR-5, FR-28: an update reply carries the frame's design warnings, as their messages
    (the page adds "Warning: "): inset -3.27 overhangs the shell faces by 3.27 mm; the
    defaults sit inside them; invalid values have no frame, so no warnings. The drawings
    of a warned design are made: it is valid."""
    v = {**straight_defaults(), **change}
    frame, _ = check(v)
    reply = run(tmp_path, op="update", values=v)
    assert reply["ok"] is True
    assert reply["warnings"] == warnings
    if frame is not None:
        assert reply["warnings"] == [w.message for w in frame.warnings]
        assert reply["problems"] == [] and isinstance(reply["side_svg"], str)


REAR_NOTE = "Stays are drawn center to center to the axle; cut them to fit the dropout."


@pytest.mark.parametrize("change, notes", [
    ({}, []),
    ({"rear_dropout": "cut_to_fit"}, [REAR_NOTE]),
    ({"rear_dropout": "cut_to_fit", "head_angle": 95}, []),
], ids=["defaults", "cut_to_fit", "refused"])
def test_update_carries_notes(tmp_path, change, notes):
    """FR-19a, FR-28: an update reply carries the cut-to-fit notes (sabcad.dropouts.cut_notes):
    none at the defaults, the rear's for a cut_to_fit rear, and none for a refused design."""
    reply = run(tmp_path, op="update", values={**defaults(), **change})
    assert reply["ok"] is True
    assert reply["notes"] == notes


def test_update_three_decimal_inset_is_a_problem(tmp_path):
    """FR-15b, FR-5: an inset with a third decimal, -0.004, is refused for it; it is never
    taken as a 0.00 mm overhang."""
    reply = run(tmp_path, op="update", values={**straight_defaults(), "cs_inset_bb": -0.004})
    assert reply["problems"] == [
        "Chainstay inset at BB shell face -0.004 has more than two decimals (cs_inset_bb)."]
    assert reply["warnings"] == []
    assert "0.00 mm" not in reply["numbers_text"]


def test_pdf_identical(tmp_path):
    """FR-30: the PDF is byte-identical to the core's, named after the design."""
    v = straight_defaults()
    reply = run(tmp_path, op="pdf", values=v, today="2026-12-01")
    assert reply == {"id": 7, "ok": True, "file": safe_name("Untitled") + ".pdf"}
    assert (tmp_path / reply["file"]).read_bytes() == make_pdf(check(v)[0], v, "2026-12-01")


def test_pdf_with_two_warnings(tmp_path):
    """FR-30, FR-5a, FR-21, FR-32: a design carrying two warnings, (a) and (b) (butted stays
    overlapping the seat tube 15 mm: open ends, and crossing by 1.40 mm), gets its PDF, not
    an internal error: the core's for the same values, byte for byte, with both warning
    lines in the title block of each of its four pages (Poppler reads them)."""
    v = {**straight_defaults(), "ss_top_style": "butted", "ss_overlap": 15.0}
    frame, problems = check(v)
    assert problems == []
    lines = [warning_line(w.message) for w in frame.warnings]
    assert [line[:28] for line in lines] == ["Warning: Butted seat stays o",
                                             "Warning: The seat stays cros"]
    reply = run(tmp_path, op="pdf", values=v, today="2026-12-01")
    assert reply == {"id": 7, "ok": True, "file": "Untitled.pdf"}
    path = tmp_path / reply["file"]
    assert path.read_bytes() == make_pdf(frame, v, "2026-12-01")
    for page in (1, 2, 3, 4):
        text = " ".join(pdf_tools.text(path, page).split())
        for line in lines:
            assert line in text, (page, line)


def test_pdf_invalid(tmp_path):
    """FR-30, FR-5: invalid values write no file and list the problems."""
    reply = run(tmp_path, op="pdf", values={**straight_defaults(), "head_angle": 95}, today="2026-12-01")
    assert reply["ok"] is False and reply["problems"]
    assert [p.name for p in tmp_path.iterdir()] == ["reply.json"]


def test_pdf_page_too_large_is_a_problem(tmp_path):
    """FR-16, FR-21: a valid design whose page would exceed 5000 mm is a problem with the
    design, not an internal error: the reply lists it in the command line's own words (its
    "- " line without the dash) and no file is written."""
    reply = run(tmp_path, op="pdf", values=HUGE, today="2026-12-01")
    assert reply == {"id": 7, "ok": False, "problems": [
        "PDF not built (PageTooLarge: page would be 5239 x 2684 mm; the limit is "
        "5000 mm per side)"]}
    assert [p.name for p in tmp_path.iterdir()] == ["reply.json"]


def test_save_identical(tmp_path):
    """FR-30: the saved file is exactly to_json(values)."""
    v = straight_defaults()
    reply = run(tmp_path, op="save", values=v)
    assert reply["file"] == safe_name(v["design_name"]) + ".sabcad.json"
    assert (tmp_path / reply["file"]).read_text() == to_json(v)


def test_save_int_value_as_javascript_sends_it(tmp_path):
    """FR-30: the page's JSON has no 73.0, only 73. Saving seat_angle 73 writes exactly the
    bytes of to_json with 73.0, as the command line does."""
    reply = run(tmp_path, op="save", values={**straight_defaults(), "seat_angle": 73})
    expected = to_json({**straight_defaults(), "seat_angle": 73.0}).encode("utf-8")
    assert (tmp_path / reply["file"]).read_bytes() == expected


def test_load_roundtrip_and_refusals(tmp_path):
    """FR-30, FR-15b: a saved design loads; bad text is refused with problems."""
    v = straight_defaults()
    assert run(tmp_path, op="load", text=to_json(v)) == {"id": 7, "ok": True, "values": v}
    three = to_json({**v, "fork_rake": 45.0}).replace("45.0", "45.125")
    reply = run(tmp_path, op="load", text=three)
    assert reply["ok"] is False and any("more than two decimals" in p for p in reply["problems"])
    for text in ["not json", "{}", '{"fileFormatVersion":"1","parameterSets":{}}', ""]:
        reply = run(tmp_path, op="load", text=text)
        assert reply["ok"] is False and reply["problems"] and "error" not in reply, text


@pytest.mark.pythonscad
def test_stl(tmp_path):
    """FR-30: the STL passes the same check the command line applies."""
    from sabcad_3d.stl import check_stl
    reply = run(tmp_path, op="stl", values=straight_defaults())
    assert reply["file"] == "Untitled.stl"
    check_stl(tmp_path / reply["file"])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Untitled.stl", "reply.json"]


def test_exception_is_reported(tmp_path):
    """FR-32: an unknown op or bad JSON is an error reply; call does not raise."""
    reply = run(tmp_path, op="nope")
    assert reply["ok"] is False and reply["id"] == 7 and "KeyError" in reply["error"]
    call("not json", str(tmp_path / "new"))
    assert json.loads((tmp_path / "new" / "reply.json").read_text())["ok"] is False


def test_request_without_values_or_id(tmp_path):
    """FR-32: a request without values gives an error reply, no exception. A request
    without an id is answered with id null: a valid update succeeds, and an unknown op is an
    error reply."""
    reply = run(tmp_path, op="update")
    assert reply["ok"] is False and reply["id"] == 7 and "KeyError" in reply["error"]
    call(json.dumps({"op": "update", "values": straight_defaults()}), str(tmp_path))
    reply = json.loads((tmp_path / "reply.json").read_text())
    assert reply["id"] is None and reply["ok"] is True
    call(json.dumps({"op": "nope"}), str(tmp_path))
    reply = json.loads((tmp_path / "reply.json").read_text())
    assert reply["id"] is None and reply["ok"] is False and reply["error"]



def test_chainstays_svg_is_the_dropout_view_then_the_chainstays(tmp_path):
    """FR-19, FR-28: the Chainstays tab's drawing is the dropout view, the chainstay view and
    the chainstays' true-length view, in that order, 60 mm apart; the Seat stays tab's is the
    seat stays' true-length view; the Side tab's the side view with the seat stay view. Each
    reply's SVG is the core's, for each rear dropout style."""
    import xml.etree.ElementTree as ET
    ns = "{http://www.w3.org/2000/svg}g"
    for style in ("vertical_hanger", "vertical", "track", "plate"):
        v = {**straight_defaults(), "rear_dropout": style}
        frame, problems = check(v)
        assert not problems
        reply = run(tmp_path, op="update", values=v)
        chains = [g.get("data-tag") for g in ET.fromstring(reply["chainstays_svg"]).iter(ns)
                  if g.get("data-tag") in ("dropoutside", "chainstayalong", "chainstaytrue")]
        assert chains == ["dropoutside", "chainstayalong", "chainstaytrue"], style
        seats = [g.get("data-tag") for g in ET.fromstring(reply["seatstays_svg"]).iter(ns)]
        assert "seatstaytrue" in seats and "plan" not in seats, style
        side = [g.get("data-tag") for g in ET.fromstring(reply["side_svg"]).iter(ns)]
        assert "seatstayalong" in side and "chainstayalong" not in side, style
        for tab, view in tab_views(frame, v).items():
            assert reply[f"{tab}_svg"] == view_svg(view, margin=screen_margin(view)), (style, tab)


def test_cutlist_identical(tmp_path):
    """FR-30, FR-35: the cut list is the core's CSV for the same values, named after the
    design with the FR-15c rule."""
    from sabcad.cutlist import cut_list, cut_list_csv
    v = {**straight_defaults(), "design_name": "Shop frame #2"}
    reply = run(tmp_path, op="cutlist", values=v)
    assert reply == {"id": 7, "ok": True, "file": safe_name("Shop frame #2") + "-cutlist.csv"}
    assert reply["file"] == "Shop_frame__2-cutlist.csv"
    expected = cut_list_csv(cut_list(check(v)[0], v))
    assert (tmp_path / reply["file"]).read_bytes() == expected.encode("utf-8")


def test_cutlist_invalid(tmp_path):
    """FR-30, FR-5: invalid values write no file and list the problems, as the PDF does."""
    reply = run(tmp_path, op="cutlist", values={**straight_defaults(), "head_angle": 95})
    assert reply["ok"] is False and reply["problems"]
    assert [p.name for p in tmp_path.iterdir()] == ["reply.json"]
