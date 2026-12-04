# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""The numbers under the drawing (PRD FR-28) lay out in columns; a row too long for its column
wraps, and its two visual lines must stay in ONE column, whatever the design and the width."""

import pytest
from conftest import open_ready, screenshot
from test_labels import WRAPS, enter

from sabcad.params import defaults

pytestmark = pytest.mark.web

DESIGNS = {"capped": {}, **WRAPS}
# The first and the last character's box of each line of the numbers' text, found by a Range
# over the text itself, so that this holds however the page splits the text into elements.
ROW_LEFTS = """() => {
  const host = document.getElementById('numbers');
  const nodes = [];
  const walker = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(), at = 0; n; n = walker.nextNode()) {
    nodes.push({n, from: at, to: at + n.length});
    at += n.length;
  }
  const where = (offset, end) => {
    const hit = nodes.find((x) => (end ? offset <= x.to : offset < x.to)) ?? nodes[nodes.length - 1];
    return [hit.n, offset - hit.from];
  };
  const out = [];
  let start = 0;
  for (const line of host.textContent.split('\\n')) {
    if (line) {
      const box = (from, to) => {
        const range = document.createRange();
        range.setStart(...where(from, false));
        range.setEnd(...where(to, true));
        const r = range.getBoundingClientRect();
        return {left: r.left, top: r.top};
      };
      out.push({text: line, first: box(start, start + 1),
                last: box(start + line.length - 1, start + line.length)});
    }
    start += line.length + 1;
  }
  return out;
}"""


@pytest.mark.parametrize("width", [1280, 900, 390])
@pytest.mark.parametrize("name", list(DESIGNS))
def test_every_number_row_is_in_one_column(page, site, name, width):
    """FR-28: a row too long for its column wraps within it: its last character is never above
    its first (that is a column break between them, the label at the foot of one column and the
    value at the head of the next). A wrap's four-digit length is what first made a row too long for its column."""
    page.set_viewport_size({"width": width, "height": 720})
    open_ready(page, site)
    enter(page, {**defaults(), **DESIGNS[name]})
    rows = page.evaluate(ROW_LEFTS)
    assert len(rows) >= 20
    for row in rows:
        first, last = row["first"], row["last"]
        assert last["top"] >= first["top"] - 1, row  # not carried into the next column
    page.locator("#numbers").scroll_into_view_if_needed()
    page.locator("#numbers").screenshot(
        path=f"tmp/wrap-ui/numbers-{name.replace(' ', '-')}-{width}-{page.context.browser.browser_type.name}.png")
