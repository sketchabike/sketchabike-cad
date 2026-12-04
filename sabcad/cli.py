# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Command line (FR-14, FR-16).

    python -m sabcad DESIGN.json [--no-stl] [--no-cutlist]
        Write DESIGN.pdf, DESIGN-cutlist.csv (the cut list, FR-35) and, when the pythonscad
        module is importable, DESIGN.stl beside the design. The base name is the file name minus ".sabcad.json", else
        minus ".json".

Exit codes: 0 success; 1 invalid design (incl. a PDF that cannot be built, e.g. a page
over 5000 mm) or wrong usage (each problem on stderr as "- message";
nothing written); 2 write failure (incl. an STL that cannot be built; then nothing is
written either).
"""

import argparse
import datetime
import importlib.util
import sys
from pathlib import Path

from sabcad.cutlist import HEADER, cut_list, cut_list_csv
from sabcad.design_io import DesignError, decimal_problems, from_json
from sabcad.drawing.sheet import make_pdf
from sabcad.outputs import BuildError, OutputError, build_output, check_pdf, write_checked
from sabcad.validate import check

OK, INVALID, WRITE_FAILED = 0, 1, 2

STL_SKIPPED = "STL skipped: pythonscad module not available"


class Refused(Exception):
    """The command cannot go ahead; `problems` lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"- {message}", file=sys.stderr)
        raise SystemExit(INVALID)


# --- shared ---------------------------------------------------------------------------

def design_from_text(text: str):
    """(frame, values, problems) for a design's JSON text, every problem found in one
    pass: structure and types (design_io), then FR-5 validation in the validator's wording
    (sabcad.validate) when the structure is sound, and the two-decimal rule (FR-15b)
    judged from the text. frame and values are None unless there is no problem."""
    decimals = decimal_problems(text)
    try:
        values = from_json(text)
    except DesignError as err:
        return None, None, err.problems + decimals
    frame, fr5 = check(values)
    problems = [p.message for p in fr5] + decimals
    return (None, None, problems) if problems else (frame, values, [])


def read_design(path: Path):
    """(frame, values, problems) for a design file: its text through design_from_text."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        return None, None, [f"{path}: cannot read ({err})"]
    return design_from_text(text)


def output_base(design: Path) -> Path:
    """Outputs sit beside the design, named after its file (FR-14)."""
    name = design.name
    for suffix in (".sabcad.json", ".json"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return design.with_name(name[: -len(suffix)])
    return design


# --- DESIGN.json -> PDF, STL ----------------------------------------------------------

def _stl_bytes(frame, values, folder: Path) -> bytes:
    """Lazy import: sabcad stays importable without pythonscad (PRD 3)."""
    from sabcad_3d.solids import stl_bytes
    return stl_bytes(frame, values, folder)


def _check_cutlist(path: Path) -> None:
    """A written cut list starts with the header line (FR-35)."""
    first = path.read_bytes().split(b"\n", 1)[0].decode("utf-8")
    if first != ",".join(HEADER):
        raise OutputError(f"{path}: not a cut list (first line {first!r})")


def build(design: Path, stl: bool, cutlist: bool = True) -> int:
    """Build the PDF (and STL) in memory, then write each through write_checked, so a
    build failure writes nothing (FR-16). A PDF that cannot be built (e.g. a page over
    FR-21's limit) is a problem with the design, exit 1; an STL that cannot be built
    (render or import failure) is a write failure, exit 2."""
    frame, values, problems = read_design(design)
    if problems:
        raise Refused(problems)
    base = output_base(design)
    pdf = base.with_name(base.name + ".pdf")
    today = datetime.date.today().isoformat()
    try:
        pdf_data = build_output("PDF", lambda: make_pdf(frame, values, today))
    except BuildError as err:
        raise Refused([str(err)]) from None
    csv_path, csv_data = base.with_name(base.name + "-cutlist.csv"), None
    if cutlist:
        try:
            csv_data = build_output(
                "cut list", lambda: cut_list_csv(cut_list(frame, values)).encode("utf-8"))
        except BuildError as err:
            raise Refused([str(err)]) from None
    skipped = stl and importlib.util.find_spec("pythonscad") is None
    stl_path, stl_data = base.with_name(base.name + ".stl"), None
    if stl and not skipped:
        try:
            stl_data = build_output("STL", lambda: _stl_bytes(frame, values, base.parent))
        except BuildError as err:
            raise OutputError(f"{stl_path}: {err}") from None

    write_checked(pdf, pdf_data, lambda p: check_pdf(p, 4))
    print(f"wrote {pdf}")
    if csv_data is not None:
        write_checked(csv_path, csv_data, _check_cutlist)
        print(f"wrote {csv_path}")
    if skipped:
        print(STL_SKIPPED)
    if stl_data is not None:
        from sabcad_3d.stl import check_stl  # lazy, as _stl_bytes (PRD 3)
        write_checked(stl_path, stl_data, check_stl)
        print(f"wrote {stl_path}")
    return OK


# --- entry point ----------------------------------------------------------------------

def _parse(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(prog="python -m sabcad",
                     description="Write the PDF, cut list CSV and STL for a design file.")
    parser.add_argument("design", type=Path)
    parser.add_argument("--no-stl", action="store_true", help="do not write the STL")
    parser.add_argument("--no-cutlist", action="store_true",
                        help="do not write the cut list CSV")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parse(sys.argv[1:] if argv is None else argv)
    except SystemExit as exit_:  # usage error (1) or --help (0): return, never exit
        return exit_.code if isinstance(exit_.code, int) else INVALID
    try:
        return build(args.design, stl=not args.no_stl, cutlist=not args.no_cutlist)
    except Refused as err:
        for problem in err.problems:
            print(f"- {problem}", file=sys.stderr)
        return INVALID
    except (OSError, OutputError) as err:
        print(f"Write failed: {err}", file=sys.stderr)
        return WRITE_FAILED
