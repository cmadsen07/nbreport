"""Shared core: containers, trust, settings, paths, recovery, code execution, layering rules."""

import ast
import os
import re
import sys
import zipfile

import pytest

import pyshared
from pyshared.app import paths
from pyshared.app.recovery import RecoveryManager, pid_alive
from pyshared.app.settings import JsonSettings
from pyshared.kernel import codeexec
from pyshared.persistence.container import Archive, ContainerError, write_members
from pyshared.security.trust import TrustStore, fingerprint, fingerprint_items

ROOT = os.path.dirname(os.path.abspath(pyshared.__file__))
ALLOWED = [re.compile(r"^manifest\.json$"), re.compile(r"^body/[a-z]+\.txt$")]


class Doc:
    def __init__(self, id, items):
        self.id = id
        self.items = items

    def has_executable_content(self):
        return any(src for _, src in self.items)

    def executable_items(self):
        return list(self.items)


def _load(path):
    with zipfile.ZipFile(path) as zf:
        ar = Archive(zf, ALLOWED)
        return ar.json("manifest.json"), {n: ar.text(n) for n in ar.names() if n.startswith("body/")}


# --------------------------------------------------------------- container

def test_container_roundtrip_and_validation(tmp_path):
    path = str(tmp_path / "doc.zip")
    write_members({"body/a.txt": "é".encode(), "manifest.json": b'{"format": "x"}'}, path, validate=_load)
    manifest, body = _load(path)
    assert manifest == {"format": "x"} and body == {"body/a.txt": "é"}
    with zipfile.ZipFile(path) as zf:
        assert zf.namelist()[0] == "manifest.json"


def test_failed_validation_keeps_original(tmp_path):
    path = str(tmp_path / "doc.zip")
    write_members({"manifest.json": b"{}"}, path, validate=_load)
    before = open(path, "rb").read()

    def bad(p):
        raise ContainerError("nope")

    with pytest.raises(ContainerError):
        write_members({"manifest.json": b'{"x": 1}'}, path, validate=bad)
    assert open(path, "rb").read() == before
    assert [n for n in os.listdir(tmp_path) if n.endswith(".tmp")] == []


@pytest.mark.parametrize("name", ["../evil.txt", "body/x.py", "C:/x", "/abs.txt"])
def test_archive_rejects_unsafe_or_unknown_members(tmp_path, name):
    path = str(tmp_path / "bad.zip")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr(name, "x")
    with zipfile.ZipFile(path) as zf, pytest.raises(ContainerError):
        Archive(zf, ALLOWED)


def test_archive_uses_application_error_class(tmp_path):
    class MyError(ContainerError):
        pass

    path = str(tmp_path / "bad.zip")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("other.bin", "x")
    with zipfile.ZipFile(path) as zf, pytest.raises(MyError):
        Archive(zf, ALLOWED, MyError)


# --------------------------------------------------------------- trust

def test_trust_store(tmp_path):
    store = TrustStore(str(tmp_path / "trust.json"))
    doc = Doc("d1", [("code:a", "x = 1")])
    assert not store.is_trusted(doc)
    store.trust(doc, "C:/r.pyreport")
    assert TrustStore(str(tmp_path / "trust.json")).is_trusted(doc)
    doc.items.append(("field:1", "x"))
    assert not store.is_trusted(doc)
    assert store.is_trusted(Doc("d2", [("code:a", "")]))  # nothing executable
    store.revoke(Doc("d1", []))
    assert store.entries() == []


def test_fingerprint_is_boundary_safe():
    assert fingerprint_items([("a", "bc")]) != fingerprint_items([("ab", "c")])
    assert fingerprint(Doc("x", [("a", None)])) == fingerprint_items([("a", "")])


# --------------------------------------------------------------- settings / paths

def test_settings_only_known_keys(tmp_path):
    class S(JsonSettings):
        DEFAULTS = {"recent_files": [], "colour": "blue"}
        MAX_RECENT = 2

    path = str(tmp_path / "s.json")
    s = S(path)
    s.set("colour", "red")
    for p in ("a", "b", "c"):
        s.add_recent(str(tmp_path / p))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('{"colour": "green", "injected": 1, "recent_files": []}')
    again = S(path)
    assert again.get("colour") == "green" and "injected" not in again.data
    with pytest.raises(KeyError):
        again.set("injected", 2)


def test_user_data_dir_env_override(tmp_path, monkeypatch):
    ident = paths.AppIdentity("Demo App", "demo", "PYSHARED_DEMO", str(tmp_path))
    monkeypatch.setenv("PYSHARED_DEMO_DATA_DIR", str(tmp_path / "data"))
    assert paths.user_data_dir(ident) == str(tmp_path / "data") and os.path.isdir(tmp_path / "data")
    monkeypatch.delenv("PYSHARED_DEMO_DATA_DIR")
    (tmp_path / "portable.txt").write_text("x")
    assert paths.user_data_dir(ident) == os.path.join(str(tmp_path), "userdata")


# --------------------------------------------------------------- recovery

def test_recovery_snapshots_and_orphans(tmp_path):
    written = {}

    def write(members, path):
        with open(path, "wb") as fh:
            fh.write(members["doc"])
        written[path] = members

    rec = RecoveryManager(str(tmp_path / "rec"), write, ".demo", untitled="Untitled demo")
    snap = rec.write_snapshot(rec.prepare({"doc": b"1"}, "abc", None, True, "fp"))
    assert snap.endswith(".demo") and os.path.exists(snap)
    other = RecoveryManager(str(tmp_path / "rec"), write, ".demo", untitled="Untitled demo")
    assert other.orphans() == []          # the writing process is still alive
    assert pid_alive(os.getpid())
    rec.discard("abc")
    assert os.listdir(tmp_path / "rec") == []


# --------------------------------------------------------------- code execution

def test_registered_kernel_dirs_are_hidden_from_tracebacks(tmp_path):
    helper = tmp_path / "appkernel"
    helper.mkdir()
    (helper / "helper_mod.py").write_text("def boom():\n    raise ValueError('x')\n")
    sys.path.insert(0, str(helper))
    try:
        import helper_mod

        def run():
            try:
                helper_mod.boom()
            except ValueError as exc:
                return codeexec.format_user_traceback(exc)

        assert "helper_mod.py" in run()
        codeexec.register_kernel_dir(str(helper))
        assert "helper_mod.py" not in run()
    finally:
        sys.path.remove(str(helper))


# --------------------------------------------------------------- layering

def _imports(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                yield node.module, node.lineno


def _py_files(sub=""):
    for base, dirs, files in os.walk(os.path.join(ROOT, sub)):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(base, f)


def test_shared_core_never_imports_applications():
    bad = [(p, m, n) for p in _py_files() for m, n in _imports(p)
           if m.split(".")[0] in ("pysheet", "pyreport")]
    assert bad == []


def test_kernel_is_stdlib_only_and_py39_compatible():
    stdlib = set(sys.stdlib_module_names)
    optional = {"numpy", "pandas", "matplotlib", "PIL"}  # imported lazily inside functions
    for path in _py_files("kernel"):
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src, feature_version=(3, 9))  # syntax must parse as Python 3.9
        assert not any(isinstance(n, ast.Match) for n in ast.walk(tree)), path
        for module, line in _imports(path):
            top = module.split(".")[0]
            assert top in stdlib or top == "pyshared" or top in optional, (path, module, line)
            assert top not in ("PySide6",), (path, module)
        top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        for node in top_level:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            assert not any(n.split(".")[0] in optional for n in names), (path, "optional package imported at top level")
