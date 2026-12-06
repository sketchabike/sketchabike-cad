# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Design files: JSON of the form {"format_version": 7, "values": {...}} (FR-13).

This module checks a file's structure and types only: its keys, the format version, and
that each value is text or a finite number as its parameter needs (true and false are not
numbers). Numbers load as floats. Ranges, choices and every cross-field rule are FR-5
validation, in one place: sabcad.validate.
"""

import decimal
import json
import math
from decimal import Decimal
from pathlib import Path

from sabcad.outputs import write_checked
from sabcad.params import MIGRATION_FILLS, PARAMS, Param, by_name

# FR-13: 2 replaced cs_spacing_bb with cs_inset_bb (FR-5); 3 replaced ss_spacing_top with
# ss_overlap, ss_top_style and ss_cap_angle (FR-5a); 4 added rear_dropout and front_dropout
# (FR-11); 5 added the taper inputs, 6 the bend inputs, 7 the seat stay wrap join radius and 8
# the rear tire width (PRD 5.2). A version-4, 5, 6 or 7 file is migrated, through each version
# in turn; an older version is refused, never converted.
FORMAT_VERSION = 8
MIGRATES_FROM = 4
_TAPER_KEYS = {p.name for p in PARAMS if p.group == "Tapers"}
_BEND_KEYS = {p.name for p in PARAMS if p.group == "Curves"}
_WRAP_KEYS = {"ss_wrap_radius"}
_TIRE_KEYS = {"rear_tire_width"}
MAX_DECIMALS = 2  # FR-15b: step 0.01 is the precision a design carries


class DesignError(ValueError):
    """A design is invalid; `problems` names every fault found."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _finite_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return False


def _check_param(p: Param, value) -> str | None:
    """Return a type fault of `value` for parameter `p`, or None."""
    if isinstance(p.default, str):  # free text and choices
        if not isinstance(value, str):
            return f"{p.name}: expected text, got {value!r}"
    elif not _finite_number(value):
        return f"{p.name}: expected a finite number, got {value!r}"
    return None


def _check_values(values) -> list[str]:
    if not isinstance(values, dict):
        return ["values: expected an object"]
    known = {p.name: p for p in PARAMS}
    problems = [f"{k}: unknown key" for k in sorted(set(values) - set(known))]
    problems += [f"{k}: missing" for k in sorted(set(known) - set(values))]
    for name in sorted(set(known) & set(values)):
        problem = _check_param(known[name], values[name])
        if problem:
            problems.append(problem)
    return problems


def _migrate_v4(values):
    """A version-4 file's values as version 5: every tube straight, that is, the tapered end
    that tube had when format 5 was current (MIGRATION_FILLS[5]), its outside diameter as stored
    (a number or not, as the page's upgrade of an autosave copies it) at the end and a taper
    length of 0 (FR-13). A tube with no outside diameter gets no end diameter. A key
    version 5 added is left as it is: from_json reports it. Anything else wrong is
    _check_values' to report."""
    if not isinstance(values, dict):
        return values
    migrated = dict(values)
    filled = dict(MIGRATION_FILLS[5])
    # the end diameter is the tube's stored outside diameter, whatever it is (_check_values
    # reports a value that is not a number); the tubes are the frozen table's
    for tube in [n.removesuffix("_taper_end") for n in filled if n.endswith("_taper_end")]:
        if f"{tube}_od" in values:
            filled[f"{tube}_taper_od"] = values[f"{tube}_od"]
    for name, value in filled.items():
        migrated.setdefault(name, value)
    return migrated


def _migrate_v5(values):
    """A version-5 file's values as version 6: every bend input at the value it had in version 6
    (MIGRATION_FILLS, never today's default), so every tube is straight (FR-13). A key
    version 6 added is left as it is: from_json reports it."""
    if not isinstance(values, dict):
        return values
    migrated = dict(values)
    for name, value in MIGRATION_FILLS[6].items():
        migrated.setdefault(name, value)
    return migrated


def _migrate_v6(values):
    """A version-6 file's values as version 7: the seat stay wrap join radius at its version-7
    value (FR-13), which only a wrap-around top uses. A key version 7 added is left as it is:
    from_json reports it."""
    if not isinstance(values, dict):
        return values
    migrated = dict(values)
    for name, value in MIGRATION_FILLS[7].items():
        migrated.setdefault(name, value)
    return migrated


def _migrate_v7(values):
    """A version-7 file's values as version 8: the rear tire width at its version-8 value, 25
    (FR-13), whatever the default is today. A key version 8 added is left as it is: from_json
    reports it."""
    if not isinstance(values, dict):
        return values
    migrated = dict(values)
    for name, value in MIGRATION_FILLS[8].items():
        migrated.setdefault(name, value)
    return migrated


def to_json(values: dict) -> str:
    problems = _check_values(values)
    if problems:
        raise DesignError(problems)
    doc = {"format_version": FORMAT_VERSION, "values": values}
    return json.dumps(doc, sort_keys=True, indent=2, allow_nan=False) + "\n"


def from_json(text: str) -> dict:
    try:
        doc = json.loads(text)
    except ValueError as err:
        raise DesignError([f"not valid JSON: {err}"]) from err
    if not isinstance(doc, dict):
        raise DesignError(["document: expected an object"])
    problems = [
        f"{k}: unknown key" for k in sorted(set(doc) - {"format_version", "values"})
    ]
    version = doc.get("format_version")
    if type(version) is not int or not MIGRATES_FROM <= version <= FORMAT_VERSION:
        problems.append(f"format_version: expected {FORMAT_VERSION}, got {version!r}")
    if "values" not in doc:
        problems.append("values: missing")
    else:
        migrating = type(version) is int and MIGRATES_FROM <= version < FORMAT_VERSION
        if migrating and isinstance(doc["values"], dict):
            # The keys of each later version are unknown to an older file.
            later = _TIRE_KEYS | (_WRAP_KEYS if version <= 6 else set()) \
                | (_BEND_KEYS if version <= 5 else set()) \
                | (_TAPER_KEYS if version == MIGRATES_FROM else set())
            problems += [f"{k}: unknown key" for k in sorted(set(doc["values"]) & later)]
            if version == MIGRATES_FROM:
                doc["values"] = _migrate_v4(doc["values"])
            if version <= 5:
                doc["values"] = _migrate_v5(doc["values"])
            if version <= 6:
                doc["values"] = _migrate_v6(doc["values"])
            doc["values"] = _migrate_v7(doc["values"])
        problems += _check_values(doc["values"])
    if problems:
        raise DesignError(problems)
    # A number written as 73 is the same value as 73.0 (JavaScript cannot write 73.0), and
    # loads as a float, so to_json writes it back as every other route does (FR-30).
    return {p.name: doc["values"][p.name] if isinstance(p.default, str)
            else float(doc["values"][p.name]) for p in PARAMS}


def _decimals(literal: Decimal) -> int:
    """Decimals of the value written as `literal`, trailing zeros not counted."""
    exact = decimal.Context(prec=max(1, len(literal.as_tuple().digits)))
    return max(0, -literal.normalize(exact).as_tuple().exponent)


def decimal_problems(text: str) -> list[str]:
    """FR-15b: number values with more than two decimals, judged from the JSON text
    itself (a float would drop digits), one message per parameter. Unparseable text,
    unknown keys and values that are not numbers are from_json's to report."""
    try:
        doc = json.loads(text, parse_float=Decimal)
    except ValueError:
        return []
    values = doc.get("values") if isinstance(doc, dict) else None
    if not isinstance(values, dict):
        return []
    numbers = {p.name for p in PARAMS if not isinstance(p.default, str)}
    return [f"{by_name(name).label} {literal} has more than two decimals ({name})."
            for name, literal in values.items()
            if name in numbers and isinstance(literal, Decimal) and literal.is_finite()
            and _decimals(literal) > MAX_DECIMALS]


def check_design(path: Path) -> None:
    """The written file must load back as a valid design (FR-16)."""
    load(path)


def save(path: Path, values: dict) -> None:
    """Check structure and types, then write via write_checked (FR-16): the old file is
    replaced only after the new one loads back. Permissions are kept. Errors propagate.
    Callers validate the values (FR-5) first."""
    write_checked(Path(path), to_json(values).encode("utf-8"), check_design)


def load(path: Path) -> dict:
    return from_json(Path(path).read_text(encoding="utf-8"))
