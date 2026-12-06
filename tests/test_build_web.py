# Copyright (C) 2026 Reagen Ward
# SPDX-License-Identifier: GPL-2.0-or-later

"""Web build (PRD FR-26, FR-27, FR-32, FR-33, FR-34). No network: fake engine files and a
fake release zip."""

import gzip
import hashlib
import http.client
import importlib.util
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

import sabcad
from sabcad.params import GROUPS, MIGRATION_FILLS, PARAMS

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("build_web", ROOT / "tools" / "build_web.py")
build_web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_web)

NAMES = ("pythonscad.js", "pythonscad.wasm", "pythonscad.data")
ZIP_URL = "https://example.invalid/releases/download/v9.9.9/engine-wasm.zip"
# What else an upstream release zip holds, besides the three engine files: none of it may
# be extracted, wherever its name points.
EXTRAS = {"notebook.html": b"<html>", "vendor/three.module.min.js": b"three",
          "sub/pythonscad.data": b"a decoy in a folder", "../escape.txt": b"outside"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_zip(entries: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture
def engine(tmp_path):
    d = tmp_path / "engine_src"
    d.mkdir()
    for n in NAMES:
        (d / n).write_bytes(f"fake {n}".encode() * 10_000)  # large, as the real ones are
    return d


@pytest.fixture
def release_zip(engine):
    """The release zip: the three engine files at its top level, and the extras."""
    return make_zip({**{n: (engine / n).read_bytes() for n in NAMES}, **EXTRAS})


@pytest.fixture
def lock(engine, release_zip):
    return {
        "upstream": "https://example.invalid/upstream",
        "release": "v9.9.9",
        "commit": "0123456789abcdef0123456789abcdef01234567",
        "last_modified": "2026-01-02",
        "zip": {"url": ZIP_URL, "sha256": sha(release_zip)},
        "files": [{"name": n, "sha256": sha((engine / n).read_bytes())} for n in NAMES],
    }


@pytest.fixture
def home(tmp_path, monkeypatch):
    """No SABCAD_ENGINE_DIR, and a home folder of the test's own; returns the folder
    that holds the build's engine caches."""
    monkeypatch.delenv("SABCAD_ENGINE_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    return tmp_path / "home" / ".cache" / "sabcad" / "engine"


def cache_of(home: Path, lock: dict) -> Path:
    return home / next(f["sha256"] for f in lock["files"] if f["name"] == "pythonscad.wasm")


def serve_zip(monkeypatch, data: bytes) -> list:
    """Replace the network with a server that answers `data`; returns the URLs fetched."""
    fetched = []

    def fake_open(url):
        fetched.append(url)
        return io.BytesIO(data)

    monkeypatch.setattr(build_web, "_open", fake_open)
    return fetched


def patch_zip(data: bytes, local_offset: int, central_offset: int, value: bytes) -> bytes:
    """`data` (a zip of one file) with `value` written at the given offsets of its local file
    header and of its central directory entry, so both headers agree."""
    changed = bytearray(data)
    for signature, offset in ((b"PK\x03\x04", local_offset), (b"PK\x01\x02", central_offset)):
        at = changed.index(signature) + offset
        changed[at:at + len(value)] = value
    return bytes(changed)


def files_under(folder: Path) -> list:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


@pytest.fixture
def built(tmp_path, engine, lock):
    return build_web.build(tmp_path / "out", engine, lock)


def test_params_json_matches_params(built):
    """FR-27: the form is generated from PARAMS, in order, plus the groups."""
    data = json.loads((built / "params.json").read_text())
    assert data["groups"] == list(GROUPS)
    assert [p["name"] for p in data["params"]] == [p.name for p in PARAMS]
    p = PARAMS[2]
    assert data["params"][2] == {
        "name": p.name, "label": p.label, "unit": p.unit, "default": p.default,
        "minimum": p.minimum, "maximum": p.maximum, "step": p.step, "group": p.group,
        "choices": None, "choice_labels": None, "hint": None}
    layout = next(q for q in data["params"] if q["name"] == "layout")
    assert layout["choices"] == ["diamond", "hellenic"]


def test_params_json_carries_the_migration_fills(built):
    """FR-13: the page upgrades an old autosave from the core's frozen table, not from the
    defaults: the same fills, keyed by the format that added them (JSON keys are text)."""
    data = json.loads((built / "params.json").read_text())
    assert data["migration_fills"] == {str(v): fills for v, fills in MIGRATION_FILLS.items()}
    assert data["migration_fills"]["6"]["chainstay_bend1_offset"] == 0.0


def test_params_json_carries_choice_labels(built):
    """FR-27, FR-15b, FR-11: each choice goes to the page with its label, the one source
    being params; inputs that are not choices carry none. Layout's are Diamond and
    Hellenic; the rear dropout's are its five 5.2 labels, in its choices' order."""
    data = json.loads((built / "params.json").read_text())
    assert {q["name"]: q["choice_labels"] for q in data["params"]} == {
        p.name: list(p.choice_labels) if p.choice_labels else None for p in PARAMS}
    by_name = {q["name"]: q for q in data["params"]}
    assert by_name["layout"]["choice_labels"] == ["Diamond", "Hellenic"]
    assert by_name["rear_dropout"]["choices"] == ["vertical_hanger", "vertical", "track",
                                                  "plate", "cut_to_fit"]
    assert by_name["rear_dropout"]["choice_labels"] == [
        "Vertical, with derailleur hanger", "Vertical, no hanger", "Track end, rear-facing",
        "Plate (simple block)", "Not listed (cut to fit)"]


def test_params_json_carries_hints(built):
    """FR-27, FR-5: each parameter's hint goes to the page with it: the chainstay inset's
    says which sign is an overhang; the others have none."""
    data = json.loads((built / "params.json").read_text())
    assert {q["name"]: q["hint"] for q in data["params"]} == {p.name: p.hint for p in PARAMS}
    inset = next(q for q in data["params"] if q["name"] == "cs_inset_bb")
    assert inset["hint"] == "positive: inside the shell face; negative: overhang"


def test_manifest_lists_exact_packages(built):
    """FR-26: the manifest lists every .py of the three packages, sorted, no caches."""
    packages = ("sabcad", "sabcad_3d", "sabcad_web")
    expected = sorted(
        p.relative_to(ROOT).as_posix()
        for pkg in packages
        for p in (ROOT / pkg).rglob("*.py")
        if "__pycache__" not in p.parts
    )
    manifest = json.loads((built / "py" / "manifest.json").read_text())
    assert manifest["files"] == expected
    assert {f.split("/")[0] for f in expected} == set(packages)
    for f in expected:
        assert (built / "py" / f).read_bytes() == (ROOT / f).read_bytes()


def test_hash_mismatch_refuses(tmp_path, engine, lock):
    """FR-32 / FR-34: one changed byte is refused, naming the file; nothing is left."""
    wasm = engine / "pythonscad.wasm"
    data = bytearray(wasm.read_bytes())
    data[0] ^= 1
    wasm.write_bytes(bytes(data))
    out = tmp_path / "out"
    with pytest.raises(build_web.BuildError, match="pythonscad.wasm"):
        build_web.build(out, engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_missing_engine_file_refuses(tmp_path, engine, lock):
    """FR-34: a missing engine file is a BuildError naming it; nothing is written."""
    (engine / "pythonscad.data").unlink()
    with pytest.raises(build_web.BuildError, match="pythonscad.data"):
        build_web.build(tmp_path / "out", engine, lock)
    assert not (tmp_path / "out").exists()


def test_precompressed_siblings(built):
    """FR-34: engine files have .gz siblings that decompress to the original."""
    for n in NAMES:
        original = (built / "engine" / n).read_bytes()
        assert gzip.decompress((built / "engine" / f"{n}.gz").read_bytes()) == original


def test_large_files_compressed(tmp_path, engine, lock, monkeypatch):
    """FR-34: every output file of 100 KB (100,000 bytes) or more, in any folder, has a .gz
    sibling that decompresses to it, and no smaller file has one. Here: the engine files, a
    page file of exactly 100,000 bytes and one in a subfolder; not one of 99,999 bytes."""
    web = tmp_path / "web"
    (web / "vendor" / "lib").mkdir(parents=True)
    (web / "index.html").write_text("<html>")
    (web / "at-limit.js").write_bytes(b"a" * 100_000)
    (web / "below.js").write_bytes(b"b" * 99_999)
    (web / "vendor" / "lib" / "big.min.js").write_bytes(b"c" * 150_000)
    monkeypatch.setattr(build_web, "WEB", web)
    out = build_web.build(tmp_path / "out", engine, lock)
    files = {p.relative_to(out).as_posix(): p for p in out.rglob("*")
             if p.is_file() and p.suffix != ".gz"}
    compressed = {p.relative_to(out).as_posix().removesuffix(".gz") for p in out.rglob("*.gz")}
    assert compressed == {name for name, p in files.items() if p.stat().st_size >= 100_000}
    assert compressed == {"at-limit.js", "vendor/lib/big.min.js",
                          *(f"engine/{n}" for n in NAMES)}
    for name in compressed:
        assert gzip.decompress((out / f"{name}.gz").read_bytes()) == files[name].read_bytes()


def test_vendored_three_compressed(built):
    """FR-34: the vendored three.js build files, each over 100 KB, ship with .gz siblings."""
    for name in ("three.module.min.js", "three.core.min.js"):
        path = built / "vendor" / "three" / name
        assert path.stat().st_size >= 100_000
        assert gzip.decompress((path.parent / f"{name}.gz").read_bytes()) == path.read_bytes()


def test_version_json(built, lock):
    """FR-33, FR-34: version.json carries the app version and the engine pin from the lock:
    the upstream repository, the release tag and commit, the files' date and sha256."""
    v = json.loads((built / "version.json").read_text())
    assert v == {
        "sabcad": sabcad.__version__,
        "engine": {
            "source": lock["upstream"],
            "release": lock["release"],
            "commit": lock["commit"],
            "last_modified": lock["last_modified"],
            "sha256": {f["name"]: f["sha256"] for f in lock["files"]},
        },
    }


def test_output_readable_by_a_server(tmp_path, engine, lock):
    """FR-34: everything the build writes is readable by a static server running as another
    user, such as the container's non-root user: every folder mode 755 and every file mode
    644, though the build assembles it in a private temporary folder, and even when the
    builder's umask keeps new files private."""
    old = os.umask(0o077)
    try:
        out = build_web.build(tmp_path / "out", engine, lock)
    finally:
        os.umask(old)
    modes = {p.relative_to(out).as_posix(): p.stat().st_mode & 0o777 for p in out.rglob("*")}
    assert out.stat().st_mode & 0o777 == 0o755
    assert {name for name in modes if (out / name).is_dir()} >= {"engine", "py", "py/sabcad"}
    wrong = {name: oct(mode) for name, mode in modes.items()
             if mode != (0o755 if (out / name).is_dir() else 0o644)}
    assert wrong == {}


def test_web_files_copied_except_lock(tmp_path, engine, lock, monkeypatch):
    """FR-34: web/ is copied into the output, but not the lock."""
    web = tmp_path / "web"
    (web / "vendor").mkdir(parents=True)
    (web / "index.html").write_text("<html>")
    (web / "vendor" / "three.js").write_text("x")
    (web / "engine.lock.json").write_text("{}")
    monkeypatch.setattr(build_web, "WEB", web)
    out = build_web.build(tmp_path / "out", engine, lock)
    assert (out / "index.html").read_text() == "<html>"
    assert (out / "vendor" / "three.js").exists()
    assert not (out / "engine.lock.json").exists()


def test_engine_dir_from_environment(tmp_path, engine, lock, monkeypatch):
    """FR-34: SABCAD_ENGINE_DIR names the local engine folder."""
    monkeypatch.setenv("SABCAD_ENGINE_DIR", str(engine))
    out = build_web.build(tmp_path / "out", lock=lock)
    assert (out / "engine" / "pythonscad.wasm").exists()


def test_download_release_zip_into_cache(tmp_path, engine, lock, release_zip, home,
                                        monkeypatch):
    """FR-34: without a local folder the build downloads the release zip once, from the
    lock's URL, and fills the cache with exactly the three engine files, as the lock pins
    them. The zip's other files, in folders or outside them, are not extracted anywhere.
    A second build uses the cache."""
    fetched = serve_zip(monkeypatch, release_zip)
    out = build_web.build(tmp_path / "out", lock=lock)
    assert fetched == [ZIP_URL]
    cache = cache_of(home, lock)
    assert files_under(home) == [f"{cache.name}/{n}" for n in sorted(NAMES)]
    for n in NAMES:
        assert (cache / n).read_bytes() == (engine / n).read_bytes()
        assert (out / "engine" / n).read_bytes() == (engine / n).read_bytes()
    assert not any(p.name in ("escape.txt", "notebook.html") for p in tmp_path.rglob("*"))
    fetched.clear()
    build_web.build(tmp_path / "out2", lock=lock)
    assert fetched == []  # the second build uses the cache


def test_zip_hash_mismatch_refused(tmp_path, engine, lock, home, monkeypatch):
    """FR-34: a downloaded zip whose sha256 is not the lock's is refused, naming the zip,
    its sha256 and the cache folder; nothing is written, not even a partial cache."""
    other = make_zip({n: (engine / n).read_bytes() for n in NAMES})  # same files, other zip
    serve_zip(monkeypatch, other)
    with pytest.raises(build_web.BuildError, match="zip") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert str(cache_of(home, lock)) in str(e.value)
    assert sha(other) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


def test_zip_file_mismatch_refused(tmp_path, engine, lock, home, monkeypatch):
    """FR-34: a zip that matches its lock entry but holds an engine file that does not
    match the lock is refused, naming the file and the cache folder; nothing is written."""
    changed = make_zip({**{n: (engine / n).read_bytes() for n in NAMES},
                        "pythonscad.data": b"not the pinned data"})
    lock["zip"]["sha256"] = sha(changed)
    serve_zip(monkeypatch, changed)
    with pytest.raises(build_web.BuildError, match="pythonscad.data") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert str(cache_of(home, lock)) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


def test_zip_without_engine_file_refused(tmp_path, engine, lock, home, monkeypatch):
    """FR-34: a zip that lacks one of the three files at its top level (here it sits only
    in a folder) is refused, naming it and the cache folder; nothing is written."""
    lacking = make_zip({"pythonscad.js": (engine / "pythonscad.js").read_bytes(),
                        "pythonscad.wasm": (engine / "pythonscad.wasm").read_bytes(),
                        "sub/pythonscad.data": (engine / "pythonscad.data").read_bytes()})
    lock["zip"]["sha256"] = sha(lacking)
    serve_zip(monkeypatch, lacking)
    with pytest.raises(build_web.BuildError, match="pythonscad.data") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert str(cache_of(home, lock)) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


class _CutShort(io.BytesIO):
    """A response whose connection drops after the first chunk."""

    def read(self, size=-1):
        if self.tell():
            raise http.client.IncompleteRead(b"", 1000)
        return super().read(size)


def _offline(url):
    raise OSError("network is unreachable")


@pytest.mark.parametrize("opener, cause", [
    (_offline, "unreachable"),
    (lambda url: _CutShort(b"x" * (3 << 20)), "IncompleteRead"),
], ids=["cannot-connect", "cut-short"])
def test_download_failure_refused(tmp_path, lock, home, monkeypatch, opener, cause):
    """FR-34: a download that fails, before or while the zip is read, is a BuildError naming
    the URL, the cause and the cache folder; nothing is written."""
    monkeypatch.setattr(build_web, "_open", opener)
    with pytest.raises(build_web.BuildError, match=cause) as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert ZIP_URL in str(e.value)
    assert str(cache_of(home, lock)) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


class _Endless:
    """A response that never ends; counts the bytes read from it."""

    def __init__(self):
        self.sent = 0

    def read(self, size=-1):
        assert size > 0, "the download must be read in chunks"
        self.sent += size
        return b"\0" * size

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_oversized_download_refused(tmp_path, lock, home, monkeypatch):
    """FR-34: the zip is read in chunks, and a download past the size limit (100 MB; here
    lowered) is refused as soon as it passes it, naming the URL, the limit and the cache
    folder; nothing is written."""
    assert build_web.MAX_DOWNLOAD_BYTES == 100_000_000
    endless = _Endless()
    monkeypatch.setattr(build_web, "_open", lambda url: endless)
    monkeypatch.setattr(build_web, "MAX_DOWNLOAD_BYTES", 5_000_000)
    with pytest.raises(build_web.BuildError, match="larger than 5000000 bytes") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert 5_000_000 < endless.sent <= 5_000_000 + build_web.CHUNK_BYTES
    assert ZIP_URL in str(e.value)
    assert str(cache_of(home, lock)) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


# Each spoils the zip's first file, pythonscad.js (patch_zip changes the first headers).
def _encrypted(data: bytes) -> bytes:
    return patch_zip(data, 6, 8, b"\x01\x00")  # general purpose flag bit 0: encrypted


def _unsupported(data: bytes) -> bytes:
    return patch_zip(data, 8, 10, b"\x61\x00")  # compression method 97, which zipfile lacks


def _corrupt(data: bytes) -> bytes:
    changed = bytearray(data)
    start = changed.index(b"PK\x03\x04") + 30 + len("pythonscad.js")
    changed[start:start + 16] = b"\xff" * 16  # the deflate stream's first bytes
    return bytes(changed)


@pytest.mark.parametrize("spoil, cause", [
    (_encrypted, "RuntimeError: .*encrypted"),
    (_unsupported, "NotImplementedError: .*compression method"),
    (_corrupt, "error: .*decompressing"),
], ids=["encrypted", "unsupported", "corrupt"])
def test_unreadable_zip_refused(tmp_path, engine, lock, home, monkeypatch, spoil, cause):
    """FR-34: a zip that matches its lock entry but whose engine file cannot be read
    (encrypted, packed with a method Python cannot unpack, or corrupt) is refused with a
    BuildError naming the zip, the cause and the cache folder; nothing is written."""
    data = spoil(make_zip({n: (engine / n).read_bytes() for n in NAMES}))
    lock["zip"]["sha256"] = sha(data)
    serve_zip(monkeypatch, data)
    with pytest.raises(build_web.BuildError, match=f"release zip.*{cause}") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert str(cache_of(home, lock)) in str(e.value)
    assert not (tmp_path / "out").exists()
    assert files_under(tmp_path / "home") == []


def test_failed_rebuild_keeps_existing_output(tmp_path, engine, lock):
    """FR-34: a refused build does not damage an earlier output."""
    out = build_web.build(tmp_path / "out", engine, lock)
    (engine / "pythonscad.js").write_bytes(b"tampered")
    with pytest.raises(build_web.BuildError):
        build_web.build(out, engine, lock)
    assert (out / "engine" / "pythonscad.js").read_bytes() != b"tampered"


def test_real_lock_matches_pin():
    """FR-32, FR-34: web/engine.lock.json pins the upstream release v1.2.2: its commit, the
    URL and sha256 of its WebAssembly zip, and the sha256 of each of the three files."""
    lock = json.loads((ROOT / "web" / "engine.lock.json").read_text())
    assert lock == {
        "upstream": "https://github.com/pythonscad/pythonscad",
        "release": "v1.2.2",
        "commit": "b83ea38696778eac4768783e3f97bf143df3a03a",
        "last_modified": "2026-11-28",
        "zip": {
            "url": "https://github.com/pythonscad/pythonscad/releases/download/v1.2.2/"
                   "pythonscad-v1.2.2-wasm.zip",
            "sha256": "dd1c60505ccec8c2f22f6f86205180c490a0401c3f67463738bd64e96c16a715",
        },
        "files": [
            {"name": "pythonscad.js",
             "sha256": "ab757219a6fd2f5a1b070c30476022db9b4f9f9758a37a10f0247d9f390878ee"},
            {"name": "pythonscad.wasm",
             "sha256": "9541e3a6e73dec813646671a36b54c2a14c3da448323e6d39bb294b824246cb8"},
            {"name": "pythonscad.data",
             "sha256": "3479a32a5b178833468a06132c13a8e5271942283ba7c505cda723fe1502b211"},
        ],
    }


def test_missing_package_refuses(tmp_path, engine, lock, monkeypatch):
    """FR-26: a missing package is a BuildError naming it; nothing is written."""
    monkeypatch.setattr(build_web, "PACKAGES", ("sabcad", "no_such_package"))
    with pytest.raises(build_web.BuildError, match="no_such_package"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_missing_web_folder_refuses(tmp_path, engine, lock, monkeypatch):
    """FR-34: a missing web/ folder is a BuildError; nothing is written."""
    monkeypatch.setattr(build_web, "WEB", tmp_path / "no_web")
    with pytest.raises(build_web.BuildError, match="web"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_shipped_copy_is_verified(tmp_path, engine, lock, monkeypatch):
    """FR-32: the copies are hashed, so a source changed after the early check is refused."""
    real_copy = build_web.shutil.copy2

    def tampering_copy(src, dst, *a, **k):
        real_copy(src, dst, *a, **k)
        if Path(dst).name == "pythonscad.js":
            Path(dst).write_bytes(b"changed in flight")

    monkeypatch.setattr(build_web.shutil, "copy2", tampering_copy)
    with pytest.raises(build_web.BuildError, match="pythonscad.js"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_failure_in_assembly_keeps_old_output(tmp_path, engine, lock, monkeypatch):
    """FR-34: a failure inside assembly leaves the old output and no temp folders."""
    out = build_web.build(tmp_path / "out", engine, lock)
    before = sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(build_web, "_compress", boom)
    with pytest.raises(RuntimeError):
        build_web.build(out, engine, lock)
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*")) == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["engine_src", "out"]


def test_failed_restore_keeps_previous_output(tmp_path, engine, lock, monkeypatch):
    """FR-34: if the swap and the restore both fail, the old output is kept, paths named."""
    out = build_web.build(tmp_path / "out", engine, lock)
    (out / "marker").write_text("previous")
    real_rename = Path.rename
    calls = []

    def flaky_rename(self, target):
        calls.append(self.name)
        if len(calls) == 1:
            return real_rename(self, target)  # out -> old
        raise OSError("disk trouble")

    monkeypatch.setattr(Path, "rename", flaky_rename)
    with pytest.raises(build_web.BuildError, match="kept at") as e:
        build_web.build(out, engine, lock)
    monkeypatch.undo()
    old = next(p for p in tmp_path.iterdir() if "-old-" in p.name)
    assert str(old) in str(e.value)
    assert (old / "marker").read_text() == "previous"


@pytest.mark.parametrize("names", [
    ("pythonscad.js", "pythonscad.wasm"),
    ("pythonscad.js", "pythonscad.wasm", "other.data"),
    ("pythonscad.js", "pythonscad.wasm", "../pythonscad.data"),
    ("pythonscad.js", "pythonscad.wasm", "sub/pythonscad.data"),
])
def test_bad_lock_names_refused(tmp_path, engine, lock, names):
    """FR-32: the lock names exactly the three engine files, with no path parts."""
    lock["files"] = [dict(lock["files"][0], name=n) for n in names]
    with pytest.raises(build_web.BuildError, match="lock"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def _set(path, value):
    """A change to the lock: `value` at `path`, a tuple of keys and indexes."""
    def change(lock):
        holder = lock
        for key in path[:-1]:
            holder = holder[key]
        holder[path[-1]] = value
    return change


@pytest.mark.parametrize("change, problem", [
    (_set(("files", 0), "pythonscad.js"), r"files\[0\] must be an object"),
    (_set(("files", 0, "name"), 5), r"files\[0\] name must be one of .*, got 5"),
    (_set(("files", 1, "sha256"), "9541E3A6" * 8), r"files\[1\] sha256 must be 64 lowercase"),
    (_set(("files", 1, "sha256"), "9541e3a6" * 7), r"files\[1\] sha256 must be 64 lowercase"),
    (_set(("files", 1, "sha256"), "g" * 64), r"files\[1\] sha256 must be 64 lowercase"),
    (_set(("files", 2, "sha256"), None), r"files\[2\] sha256 must be 64 lowercase"),
    (_set(("files",), {"name": "pythonscad.js"}), r"files must be a list"),
    (_set(("zip", "url"), "file:///etc/hostname"), r"zip url must be an https URL"),
    (_set(("zip", "url"), "http://example.invalid/e.zip"), r"zip url must be an https URL"),
    (_set(("zip", "sha256"), "DD1C" * 16), r"zip sha256 must be 64 lowercase"),
], ids=["entry-not-object", "name-not-string", "sha-uppercase", "sha-short", "sha-not-hex",
        "sha-missing", "files-not-list", "url-file", "url-http", "zip-sha-uppercase"])
def test_malformed_lock_refused(tmp_path, engine, lock, change, problem):
    """FR-32, FR-34: every lock entry is checked before it is used: each file is an object
    whose name is one of the three engine files and whose sha256 is 64 lowercase hex digits,
    and the zip has an https URL and such a sha256. Otherwise the build raises BuildError
    naming the problem, and nothing is written."""
    change(lock)
    with pytest.raises(build_web.BuildError, match=f"lock's {problem}"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_poisoned_cache_refused(tmp_path, engine, lock, home):
    """FR-32, FR-34: a cache folder holding a wrong-hash file is refused, naming the file
    and the cache folder."""
    cache = cache_of(home, lock)
    cache.mkdir(parents=True)
    for n in NAMES:
        (cache / n).write_bytes((engine / n).read_bytes())
    (cache / "pythonscad.data").write_bytes(b"poison")
    with pytest.raises(build_web.BuildError, match="pythonscad.data") as e:
        build_web.build(tmp_path / "out", lock=lock)
    assert str(cache) in str(e.value)
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("path", [("release",), ("commit",), ("upstream",),
                                  ("last_modified",), ("zip",), ("zip", "url"),
                                  ("zip", "sha256")])
def test_incomplete_lock_refused(tmp_path, engine, lock, path):
    """FR-34: a lock without the release tag, commit, repository, date, or the zip's URL
    or sha256 is refused, naming what it lacks; nothing is written."""
    holder = lock
    for key in path[:-1]:
        holder = holder[key]
    del holder[path[-1]]
    with pytest.raises(build_web.BuildError, match=f"lock.*{path[-1]}"):
        build_web.build(tmp_path / "out", engine, lock)
    assert [p.name for p in tmp_path.iterdir()] == ["engine_src"]


def test_gzip_is_deterministic(tmp_path, engine, lock):
    """FR-34: two builds give identical .gz bytes."""
    a = build_web.build(tmp_path / "a", engine, lock)
    b = build_web.build(tmp_path / "b", engine, lock)
    for n in NAMES:
        assert (a / "engine" / f"{n}.gz").read_bytes() == (b / "engine" / f"{n}.gz").read_bytes()


def test_brotli_siblings_when_available(tmp_path, engine, lock, monkeypatch):
    """FR-34: with brotli importable, .br siblings are written with its output."""
    import sys
    import types

    fake = types.ModuleType("brotli")
    fake.compress = lambda data: b"BR" + data
    monkeypatch.setitem(sys.modules, "brotli", fake)
    out = build_web.build(tmp_path / "out", engine, lock)
    for n in NAMES:
        assert (out / "engine" / f"{n}.br").read_bytes() == b"BR" + (engine / n).read_bytes()


def test_bridge_imports_only_shipped_packages():
    """FR-26, FR-34: every repository package that importing the bridge loads is one the
    build ships, so the page's bridge import cannot fail on a package left out."""
    import subprocess
    import sys

    code = "import sys, sabcad_web.bridge; print('\\n'.join(sys.modules))"
    loaded = subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True,
                            capture_output=True, text=True).stdout.split()
    ours = {p.parent.name for p in ROOT.glob("*/__init__.py")}
    assert {m.split(".")[0] for m in loaded} & ours <= set(build_web.PACKAGES)
