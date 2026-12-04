# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The design a new user first sees is clean (PRD 5.2): the defaults give no refusal and no
design warning, so a default change that warns fails here. Warnings are never hidden to meet
this; the test reads what the core produces (check)."""

import pytest

from sabcad.params import PARAMS, defaults
from sabcad.validate import check

CHOICES = [(p.name, c) for p in PARAMS if p.choices for c in p.choices
           if c != defaults()[p.name]]


def _outcome(**changes):
    frame, problems = check(dict(defaults(), **changes))
    assert frame is not None, [p.message for p in problems]
    return frame, [w.message for w in frame.warnings]


def test_defaults_have_no_refusal_and_no_warning():
    _, warnings = _outcome()
    assert warnings == []


def test_defaults_with_wraparound_have_no_refusal_and_no_warning():
    """At the default offset the wrap clears the top tube (and may touch it)."""
    _, warnings = _outcome(ss_top_style="wraparound")
    assert warnings == []


def test_defaults_with_butted_keep_the_overlap_warning():
    """Real at these tube sizes: the butted stays cannot be clean on a 28.6 mm seat tube."""
    _, warnings = _outcome(ss_top_style="butted")
    assert len(warnings) == 1 and "overlap" in warnings[0], warnings


@pytest.mark.parametrize("name,choice", [c for c in CHOICES
                                         if c != ("ss_top_style", "butted")],
                         ids=lambda v: str(v))
def test_every_other_single_choice_is_clean(name, choice):
    _, warnings = _outcome(**{name: choice})
    assert warnings == []
