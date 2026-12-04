# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Button wording on the web page (PRD FR-28)."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"

# "Fit" in bike CAD means rider fit, so the view-reset button must not be called that.
# A visible label (>Fit<), or a title, aria-label or name attribute, or a string "Fit" / 'Fit'.
FIT_LABEL = re.compile(
    r""">\s*Fit\s*<|(?:title|aria-label|name)\s*=\s*["']Fit["']|"Fit"|'Fit'""")


def test_no_fit_label_left_in_web():
    """FR-28: no button is labelled or named "Fit"; the view-reset button is "Reset view"."""
    for name in ("index.html", "app.js", "guide.html"):
        found = FIT_LABEL.findall((WEB / name).read_text(encoding="utf-8"))
        assert not found, f"web/{name} still labels a button Fit: {found}"
    assert ">Reset view<" in (WEB / "index.html").read_text(encoding="utf-8")
