# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Assemble the static web site into dist/web (PRD FR-26, FR-27, FR-32 to FR-34).

Usage: python tools/build_web.py [--out dist/web]

The engine is an upstream PythonSCAD release, pinned in web/engine.lock.json. Its three
files come from, in order: the `engine_dir` argument, $SABCAD_ENGINE_DIR, the cache
~/.cache/sabcad/engine/<sha256 of the wasm>/, then the release's WebAssembly zip, which
is downloaded, checked against the lock's sha256, and from which exactly the three files
are read by name into that cache. Every file is verified against the lock; on any mismatch
the build raises BuildError and writes nothing. Everything it writes is readable by a web
server running as another user.
"""

import argparse
import gzip
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import sabcad  # noqa: E402
from sabcad.params import GROUPS, MIGRATION_FILLS, PARAMS  # noqa: E402

WEB = ROOT / "web"
LOCK = "engine.lock.json"
PACKAGES = ("sabcad", "sabcad_3d", "sabcad_web")
ENGINE_WASM = "pythonscad.wasm"
ENGINE_FILES = ("pythonscad.js", "pythonscad.wasm", "pythonscad.data")
LARGE_BYTES = 100_000  # FR-34: files of 100 KB or more get compressed siblings
COMPRESSED = (".gz", ".br")
LOCK_TEXT = ("upstream", "release", "commit", "last_modified")  # the pin's descriptive keys
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
MAX_DOWNLOAD_BYTES = 100_000_000  # the release zip is about 12 MB; anything past this is refused
CHUNK_BYTES = 1 << 20
DIR_MODE, FILE_MODE = 0o755, 0o644  # the output, for a web server running as another user


class BuildError(Exception):
    """The build refused to produce output."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _check_hash(what: str, actual: str, expected: str) -> None:
    if actual != expected:
        raise BuildError(
            f"{what} does not match the lock: expected sha256 {expected}, got {actual}")


def _verify(directory: Path, lock: dict) -> None:
    for f in lock["files"]:
        path = directory / f["name"]
        if not path.is_file():
            raise BuildError(f"engine file missing: {f['name']} (looked in {directory})")
        _check_hash(f"engine file {f['name']} in {directory}", _sha256(path.read_bytes()),
                    f["sha256"])


def _open(url: str):
    """The server's response for `url`, to be read in chunks."""
    return urllib.request.urlopen(url, timeout=300)


def _download(url: str) -> tuple[bytes, str]:
    """The body at `url` and its sha256, hashed as it is read. BuildError as soon as it
    passes MAX_DOWNLOAD_BYTES; OSError or HTTPException if the download fails."""
    digest, chunks, size = hashlib.sha256(), [], 0
    with _open(url) as response:
        while chunk := response.read(CHUNK_BYTES):
            size += len(chunk)
            if size > MAX_DOWNLOAD_BYTES:
                raise BuildError(f"the download from {url} is larger than "
                                 f"{MAX_DOWNLOAD_BYTES} bytes")
            digest.update(chunk)
            chunks.append(chunk)
    return b"".join(chunks), digest.hexdigest()


def _cache_dir(lock: dict) -> Path:
    wasm = next(f for f in lock["files"] if f["name"] == ENGINE_WASM)
    return Path.home() / ".cache" / "sabcad" / "engine" / wasm["sha256"]


def _engine_from_zip(lock: dict, cache: Path) -> dict:
    """Download the release zip, verify it, and return the three engine files' bytes, read
    by their names from its top level and verified. Nothing is written."""
    url = lock["zip"]["url"]
    try:
        try:
            data, actual = _download(url)
        except (OSError, http.client.HTTPException) as e:
            raise BuildError(f"could not download the engine release zip from {url}: "
                             f"{type(e).__name__}: {e}") from e
        _check_hash(f"the release zip from {url}", actual, lock["zip"]["sha256"])
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                files = {f["name"]: z.read(f["name"]) for f in lock["files"]}
        except Exception as e:  # missing, encrypted, unsupported or corrupt: no engine files
            raise BuildError(f"the release zip from {url} cannot give the engine files: "
                             f"{type(e).__name__}: {e}") from e
        for f in lock["files"]:
            _check_hash(f"engine file {f['name']} in the release zip",
                        _sha256(files[f["name"]]), f["sha256"])
    except BuildError as e:
        raise BuildError(f"{e}; nothing was written to the cache {cache}") from e
    return files


def _fetch_into_cache(lock: dict) -> Path:
    cache = _cache_dir(lock)
    if cache.is_dir():
        return cache
    files = _engine_from_zip(lock, cache)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=cache.parent))
    try:
        for name, data in files.items():
            (tmp / name).write_bytes(data)
        _verify(tmp, lock)
        tmp.rename(cache)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return cache


def _engine_source(engine_dir: Path | None, lock: dict) -> Path:
    if engine_dir is not None:
        return Path(engine_dir)
    env = os.environ.get("SABCAD_ENGINE_DIR")
    if env:
        return Path(env)
    return _fetch_into_cache(lock)


def _package_files() -> list[str]:
    files = []
    for pkg in PACKAGES:
        found = [p.relative_to(ROOT).as_posix() for p in (ROOT / pkg).rglob("*.py")
                 if "__pycache__" not in p.parts]
        if not found:
            raise BuildError(f"package {pkg} is missing or has no .py files")
        files += found
    return sorted(files)


def _sha256_problem(where: str, value) -> list[str]:
    if isinstance(value, str) and SHA256_HEX.fullmatch(value):
        return []
    return [f"the lock's {where} sha256 must be 64 lowercase hex digits, got {value!r}"]


def _file_problems(files) -> list[str]:
    """What is wrong with the lock's `files`: a list of {name, sha256}, one per engine file."""
    if not isinstance(files, list):
        return [f"the lock's files must be a list of {{name, sha256}}, got {files!r}"]
    problems = []
    for i, f in enumerate(files):
        if not isinstance(f, dict):
            problems.append(f"the lock's files[{i}] must be an object, got {f!r}")
            continue
        if f.get("name") not in ENGINE_FILES:
            problems.append(f"the lock's files[{i}] name must be one of {list(ENGINE_FILES)}, "
                            f"got {f.get('name')!r}")
        problems += _sha256_problem(f"files[{i}]", f.get("sha256"))
    names = [f.get("name") for f in files if isinstance(f, dict)]
    if not problems and sorted(names) != sorted(ENGINE_FILES):
        problems.append(f"the lock's files must name exactly {list(ENGINE_FILES)}, got {names}")
    return problems


def _check_lock(lock: dict) -> None:
    """The lock as FR-34 describes it, or BuildError naming every problem."""
    if not isinstance(lock, dict):
        raise BuildError(f"the lock must be a JSON object, got {lock!r}")
    zip_entry = lock.get("zip")
    lacking = [key for key in LOCK_TEXT if not isinstance(lock.get(key), str)]
    if not isinstance(zip_entry, dict):
        lacking.append("zip")
    else:
        lacking += [f"zip {key}" for key in ("url", "sha256") if key not in zip_entry]
    if lacking:
        raise BuildError(f"the lock lacks: {', '.join(lacking)}")
    problems = _file_problems(lock.get("files"))
    url = zip_entry["url"]
    if not (isinstance(url, str) and urllib.parse.urlsplit(url).scheme == "https"
            and urllib.parse.urlsplit(url).netloc):
        problems.append(f"the lock's zip url must be an https URL, got {url!r}")
    problems += _sha256_problem("zip", zip_entry["sha256"])
    if problems:
        raise BuildError("; ".join(problems))


def _params_json() -> dict:
    return {
        "params": [
            {"name": p.name, "label": p.label, "unit": p.unit, "default": p.default,
             "minimum": p.minimum, "maximum": p.maximum, "step": p.step,
             "group": p.group,
             "choices": list(p.choices) if p.choices else None,
             "choice_labels": list(p.choice_labels) if p.choice_labels else None,
             "hint": p.hint}
            for p in PARAMS
        ],
        "groups": list(GROUPS),
        # FR-13: the table the core's migrations fill from; the page's upgrade of an old
        # autosave reads it too, so the two never differ (JSON keys are text).
        "migration_fills": {str(v): fills for v, fills in MIGRATION_FILLS.items()},
    }


def _write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _compress(directory: Path) -> None:
    """Write a .gz sibling (and a .br one, with brotli) of every large file in `directory`
    and its subfolders: every file of LARGE_BYTES or more (FR-34)."""
    try:
        import brotli  # noqa: F401
    except ImportError:
        print("note: brotli is not installed; writing .gz siblings only")
        brotli = None
    large = sorted(p for p in directory.rglob("*") if p.is_file()
                   and p.suffix not in COMPRESSED and p.stat().st_size >= LARGE_BYTES)
    for path in large:
        data = path.read_bytes()
        # mtime=0 keeps the output reproducible.
        path.with_name(f"{path.name}.gz").write_bytes(gzip.compress(data, 9, mtime=0))
        if brotli:
            path.with_name(f"{path.name}.br").write_bytes(brotli.compress(data))


def _readable_by_all(directory: Path) -> None:
    """Give `directory` and everything in it the output's modes, whatever the umask and the
    source files' modes were (FR-34: a server running as another user reads them)."""
    directory.chmod(DIR_MODE)
    for path in directory.rglob("*"):
        path.chmod(DIR_MODE if path.is_dir() else FILE_MODE)


def _assemble(tmp: Path, source: Path, lock: dict, files: list[str]) -> None:
    for item in WEB.iterdir():
        if item.name == LOCK:
            continue
        if item.is_dir():
            shutil.copytree(item, tmp / item.name)
        else:
            shutil.copy2(item, tmp / item.name)
    engine = tmp / "engine"
    engine.mkdir()
    names = [f["name"] for f in lock["files"]]
    for n in names:
        shutil.copy2(source / n, engine / n)
    _verify(engine, lock)  # what ships, not the source

    for f in files:
        dest = tmp / "py" / f
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dest)
    _write_json(tmp / "py" / "manifest.json", {"files": files})
    _write_json(tmp / "params.json", _params_json())
    _write_json(tmp / "version.json", {
        "sabcad": sabcad.__version__,
        "engine": {
            "source": lock["upstream"],
            "release": lock["release"],
            "commit": lock["commit"],
            "last_modified": lock["last_modified"],
            "sha256": {f["name"]: f["sha256"] for f in lock["files"]},
        },
    })
    _compress(tmp)
    _readable_by_all(tmp)


def build(out: Path, engine_dir: Path | None = None, lock: dict | None = None) -> Path:
    """Build the site into `out`, replacing it only on success. Returns `out`."""
    out = Path(out)
    if lock is None:
        if not (WEB / LOCK).is_file():
            raise BuildError(f"{WEB / LOCK} is missing")
        lock = json.loads((WEB / LOCK).read_text(encoding="utf-8"))
    _check_lock(lock)
    if not WEB.is_dir():
        raise BuildError(f"web folder is missing: {WEB}")
    files = _package_files()
    source = _engine_source(engine_dir, lock)
    _verify(source, lock)

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out.name}-build-", dir=out.parent))
    old = None
    keep_old = False
    try:
        _assemble(tmp, source, lock, files)
        if out.exists():
            old = out.with_name(f".{out.name}-old-{os.getpid()}")
            out.rename(old)
        try:
            tmp.rename(out)
        except BaseException as swap_error:
            if old is not None:
                try:
                    old.rename(out)
                except OSError:
                    keep_old = True
                    raise BuildError(
                        f"could not put the new build in place ({swap_error}) and could "
                        f"not restore the previous output; it is kept at {old}, "
                        f"new build at {tmp}") from swap_error
            raise
    finally:
        if not keep_old:
            shutil.rmtree(tmp, ignore_errors=True)
            if old is not None:
                shutil.rmtree(old, ignore_errors=True)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the Sketch-A-Bike CAD web site.")
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "web")
    args = ap.parse_args(argv)
    try:
        out = build(args.out)
    except BuildError as e:
        print(f"build refused: {e}", file=sys.stderr)
        return 1
    print(f"built {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
