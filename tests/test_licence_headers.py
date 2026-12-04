# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Copyright and licence lines (PRD section 3, "Licence").

Every source file written for this project starts with two lines, in its file type's comment
form: `Copyright (C) 2026 Reagen Ward`, then `SPDX-License-Identifier: GPL-2.0-or-later`.
That covers Python, JS, HTML, CSS, build and deployment files, and tests. They come after a
shebang or a Python encoding line, and in a whole HTML document right after its doctype.
Vendored third-party files keep their own notices, and files that are not source written
here, or that cannot hold a comment (JSON), carry none.
"""

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LINES = ("Copyright (C) 2026 Reagen Ward", "SPDX-License-Identifier: GPL-2.0-or-later")

# Each line's comment form, (before, after), by file type.
HASH = ("# ", "")
BY_SUFFIX = {".py": HASH, ".toml": HASH, ".txt": HASH, ".sh": HASH, ".js": ("// ", ""),
             ".css": ("/* ", " */"), ".html": ("<!-- ", " -->")}
DEPLOY_NAMES = re.compile(r"(Caddyfile[^/]*|[^/]*Containerfile|Dockerfile)$")

# Not source written for this project, or unable to hold a comment: third-party files (with
# their own notices), JSON, Markdown and the other documents, images, generated files (the
# lock of the Python environment) and the licence text itself.
NOT_SOURCE_FOLDERS = ("web/vendor/",)
NOT_SOURCE_SUFFIXES = {".json", ".csv", ".md", ".png", ".pdf", ".lock"}
NOT_SOURCE_NAMES = {"LICENSE", ".gitignore"}

# What may come before the two lines (Python's encoding line: PEP 263).
PRELUDE = re.compile(r"#!.*|[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+.*|<!doctype html>",
                     re.IGNORECASE)


def repository_files() -> list[str]:
    """The repository's files, as `git ls-files` lists them from its root: the tracked ones
    and the untracked ones git does not ignore, so a new file is checked before it is staged.
    A tracked file deleted from the working tree is no longer one of them."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO, check=True, capture_output=True).stdout.decode("utf-8")
    return sorted({name for name in listed.split("\0") if name and (REPO / name).is_file()})


def comment_form(name: str) -> tuple[str, str] | None:
    """How a source file's comment lines look, or None if it is not a source file."""
    path = Path(name)
    if name.startswith(NOT_SOURCE_FOLDERS) or path.suffix in NOT_SOURCE_SUFFIXES \
            or path.name in NOT_SOURCE_NAMES:
        return None
    if DEPLOY_NAMES.search(name):
        return HASH
    if path.suffix not in BY_SUFFIX:
        raise ValueError(f"{name}: not known as source or as not source; classify it here")
    return BY_SUFFIX[path.suffix]


def lacking(name: str, form: tuple[str, str]) -> list[str]:
    """The two lines this file does not start with, after its prelude."""
    lines = (REPO / name).read_text(encoding="utf-8").splitlines()
    start = 0
    while start < len(lines) and PRELUDE.fullmatch(lines[start]):
        start += 1
    before, after = form
    head = lines[start:start + 2]
    return [line for i, line in enumerate(LINES)
            if i >= len(head) or head[i] != f"{before}{line}{after}"]


def test_every_repository_file_is_classified():
    """PRD 3, "Licence": every file of the repository, tracked or new and not ignored, is
    either a source file of a known type or one that carries no lines (vendored, JSON,
    documents, generated), so no new kind of source file escapes the check. The source files
    include each kind the PRD names."""
    unknown, sources = [], []
    for name in repository_files():
        try:
            form = comment_form(name)
        except ValueError as error:
            unknown.append(str(error))
            continue
        if form:
            sources.append(name)
    assert unknown == []
    for kind in ("sabcad/cli.py", "sabcad_web/bridge.py",
                 "tools/build_web.py", "tests/test_cli.py", "tests/e2e_web/conftest.py",
                 "web/app.js", "web/index.html", "web/guide.html", "web/style.css",
                 "deploy/Caddyfile.static", "deploy/sabcad-web.Containerfile"):
        assert kind in sources


def test_source_files_start_with_licence_lines():
    """PRD 3, "Licence": every source file written for this project starts with
    `Copyright (C) 2026 Reagen Ward`, then `SPDX-License-Identifier: GPL-2.0-or-later`, in
    its comment form. The failure names every file that lacks either line."""
    missing = {}
    for name in repository_files():
        form = comment_form(name)
        if form and (lines := lacking(name, form)):
            missing[name] = lines
    assert not missing, "\n".join(
        [f"{len(missing)} source files lack a licence line:"]
        + [f"{name}: lacks {' and '.join(repr(line) for line in lines)}"
           for name, lines in missing.items()])


def test_no_svg_in_repository():
    """PRD FR-11, our own shapes: no SVG file is in the repository, tracked or untracked
    and not ignored, so no reference drawing or traced outline enters it."""
    svgs = [name for name in repository_files() if name.lower().endswith(".svg")]
    assert svgs == []
