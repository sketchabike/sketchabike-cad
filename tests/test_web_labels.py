# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Button wording on the web page (PRD FR-28)."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"

# "Fit" in bike CAD means rider fit, so the view-reset button must not be called that. Only that
# control is checked: the planned fit-first input mode (PRD section 2) may well use the word.
RESET_BUTTON = re.compile(
    r"""(<button\b[^>]*\bid\s*=\s*["']reset-view["'][^>]*>)(.*?)</button>""", re.S | re.I)
LABEL_ATTRS = re.compile(r"""\b(?:title|aria-label)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
FIT = re.compile(r"\bfit\b", re.I)


def test_reset_view_button_is_not_called_fit():
    """FR-28: the view-reset button reads "Reset view", no tooltip or accessible name of it says
    "Fit", and no line of the page's script that handles it does either."""
    buttons = RESET_BUTTON.findall((WEB / "index.html").read_text(encoding="utf-8"))
    assert len(buttons) == 1, f"expected one #reset-view button, found {len(buttons)}"
    tag, inner = buttons[0]
    assert " ".join(re.sub(r"<[^>]*>", " ", inner).split()) == "Reset view"
    labels = [double or single for double, single in LABEL_ATTRS.findall(tag)]
    assert not [label for label in labels if FIT.search(label)], labels
    script = [line for line in (WEB / "app.js").read_text(encoding="utf-8").splitlines()
              if "reset-view" in line]
    assert script, "app.js no longer wires up #reset-view"
    assert not [line for line in script if FIT.search(line)], script
