# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""three.js, vendored for the web page's 3D view at a pinned version (PRD FR-26, FR-29).

web/vendor/three/VERSION records the npm package tarball the files come from and each file's
sha256. The page loads three.js only from its own folder: index.html's import map maps
"three" to the vendored build, which the vendored add-ons import.
"""

import hashlib
import json
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
THREE = WEB / "vendor" / "three"
FILES = {"three.module.min.js", "three.core.min.js", "STLLoader.js", "OrbitControls.js",
         "LICENSE"}
# VERSION's file lines: "<sha256>  <file>  <path in the tarball>".
PINNED = re.compile(r"^([0-9a-f]{64})  (\S+)  (package/\S+)$", re.MULTILINE)
# Any import or export that names a module, and its specifier: `import x from "m"`,
# `import {a as b} from "m"`, `import * as m from "m"`, `import "m"`, `import("m")`,
# `export * from "m"`, `export {a} from "m"`, minified or not.
IMPORT = re.compile(
    r"""\b(?:import|export)\s*(?:\(\s*|[\w*{}\s,$]+?\s*from\s*)?["']([^"']+)["']""")
# Comments, which may quote import lines (three.js's doc comments do): /* ... */ blocks, and
# lines that are only a // comment.
COMMENT = re.compile(r"/\*.*?\*/|^\s*//.*?$", re.DOTALL | re.MULTILINE)


def imports(text: str) -> list[str]:
    return IMPORT.findall(COMMENT.sub("", text))


def test_three_files_match_version():
    """FR-29: the vendored files are exactly the ones VERSION lists, each with the sha256 it
    records, and the license is three.js's MIT license."""
    version = (THREE / "VERSION").read_text(encoding="utf-8")
    pinned = {name: digest for digest, name, _ in PINNED.findall(version)}
    assert set(pinned) == FILES
    assert {p.name for p in THREE.iterdir()} == FILES | {"VERSION"}
    for name, digest in pinned.items():
        assert hashlib.sha256((THREE / name).read_bytes()).hexdigest() == digest, name
    assert re.search(r"three-(\d+\.\d+\.\d+)\.tgz", version)
    assert (THREE / "LICENSE").read_text(encoding="utf-8").startswith("The MIT License")


def test_three_imports_resolve_in_web():
    """FR-26, FR-29: the import map, before any module script, maps "three" to the vendored
    build, and every import in the 3D view's modules and the vendored files is "three" or a
    file beside the importing one, never another host."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    found = re.search(r'<script type="importmap">(.*?)</script>', html, re.DOTALL)
    assert found
    three = "./vendor/three/three.module.min.js"
    assert json.loads(found.group(1)) == {"imports": {"three": three}}
    assert html.index('type="importmap"') < html.index('type="module"')
    targets = {}
    for path in [WEB / "app.js", WEB / "model.js", *sorted(THREE.glob("*.js"))]:
        text = path.read_text(encoding="utf-8")
        for specifier in imports(text):
            target = WEB / three if specifier == "three" else path.parent / specifier
            assert specifier == "three" or specifier.startswith("./"), (path.name, specifier)
            assert target.is_file(), (path.name, specifier)
            targets.setdefault(path.name, set()).add(specifier)
    assert targets["model.js"] == {"three", "./vendor/three/OrbitControls.js",
                                   "./vendor/three/STLLoader.js"}
    assert targets["app.js"] == {"./model.js"}
    assert targets["STLLoader.js"] == targets["OrbitControls.js"] == {"three"}
    assert targets["three.module.min.js"] == {"./three.core.min.js"}
