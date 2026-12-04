"""M9: the self-test, the Office helper command, the build scripts' guard against building into the repository."""

import os
import subprocess
import sys

import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # pyreport/
REPO = os.path.dirname(PROJECT)


def test_self_test_passes_from_source(tmp_path):
    report = tmp_path / "report.txt"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYREPORT_DATA_DIR=str(tmp_path / "data"))
    res = subprocess.run([sys.executable, "-m", "pyreport", "--self-test", "--report", str(report),
                          "--python", sys.executable], cwd=PROJECT, env=env, capture_output=True, text=True, timeout=300)
    text = report.read_text(encoding="utf-8")
    assert res.returncode == 0, text + res.stderr[-2000:]
    assert "RESULT: OK" in text
    for check in ("packages", "document format", "editor page", "python kernel", "docx export", "sheet figures",
                  "pictures", "trust store"):
        assert "PASS  " + check in text, text


def test_version_flag():
    from pyreport import __version__

    res = subprocess.run([sys.executable, "-m", "pyreport", "--version"], cwd=PROJECT, capture_output=True, text=True,
                         timeout=60)
    assert res.returncode == 0 and res.stdout.strip() == "PyReport %s" % __version__


def test_helper_commands(monkeypatch, tmp_path):
    from pyreport.export import helper

    cmd = helper.command("word_pdf", ["a.docx", "a.pdf"])
    assert cmd == [sys.executable, "-m", "pyreport.export.word_pdf", "a.docx", "a.pdf"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "PyReport.exe"))
    assert helper.command("excel_charts", ["w.xlsx", "out"]) == [
        str(tmp_path / helper.HELPER_EXE), "excel_charts", "w.xlsx", "out"]
    with pytest.raises(ValueError):
        helper.command("rm", [])
    assert helper.main(["nothing"]) == 2


@pytest.mark.parametrize("script", [os.path.join(PROJECT, "packaging", "build_windows.py"),
                                    os.path.join(REPO, "pysheet", "packaging", "build_windows.py")])
def test_build_scripts_refuse_to_build_into_the_repository(script):
    for out in (os.path.join(REPO, "dist"), os.path.join(os.path.dirname(script), "..", "build"), REPO):
        res = subprocess.run([sys.executable, script, "--out", out, "--no-zip"], cwd=os.path.dirname(os.path.dirname(script)),
                             capture_output=True, text=True, timeout=60)
        assert res.returncode != 0 and "refusing to build into" in (res.stderr + res.stdout), res.stderr
    assert not os.path.exists(os.path.join(REPO, "dist"))


def test_no_executables_or_batch_files_in_the_repository():
    bad = []
    for dirpath, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "node_modules", "__pycache__", ".test_tmp")]
        for f in files:
            if f.lower().endswith((".exe", ".dll", ".bat", ".cmd", ".com", ".msi", ".ps1", ".pyd")):
                bad.append(os.path.relpath(os.path.join(dirpath, f), REPO))
    assert not bad, bad
