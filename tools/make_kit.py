"""Build the nbreport kit: one zip with everything needed on a new computer (see SETUP.md and MAIL-SAFE.md).

    python tools/make_kit.py [--out FILE]      # nbreport-kit-<version>.zip in the repository folder
    python tools/make_kit.py --mail-safe       # nbreport-kit-<version>-mailsafe.zip, which Gmail does not block

The zip holds the guides and the setup script from the repository root, the VS Code extension
(``nbreport-references-<version>.vsix``, built fresh from ``python/nbreport/vscode-extension``), and the four
Python packages as source (shared, pysheet, pyreport, nbreport). Tests, CI and packaging files, build outputs,
caches and the editor's npm sources are left out, and the build stops if any program or batch file would be
included.

Gmail (and some other mail systems) refuse any attachment that contains JavaScript, and look inside zip files
to find it. ``--mail-safe`` carries each blocked file as readable text (``foo.js`` -> ``foo.js.txt``) and
leaves the ``.vsix`` out; ``setup_nbreport.py`` renames the files back and builds the extension from its source,
so that kit installs everything (MAIL-SAFE.md, which goes into it, explains this to the person receiving it).
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import json
import os
import sys
import tempfile
import zipfile

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # the repository root is the kit's root
PY = os.path.join(KIT, "python")

FORBIDDEN = (".exe", ".dll", ".bat", ".cmd", ".com", ".msi", ".ps1", ".pyd", ".so", ".vbs")
# The file types Gmail refuses as attachments (and finds inside zips); only .js and .vsix occur in the kit.
MAIL_BLOCKED = (".ade", ".adp", ".apk", ".appx", ".bat", ".cab", ".chm", ".cmd", ".com", ".cpl", ".dll", ".dmg",
                ".exe", ".hta", ".ins", ".isp", ".iso", ".jar", ".js", ".jse", ".lib", ".lnk", ".mde", ".msc",
                ".msi", ".msix", ".msp", ".mst", ".nsh", ".pif", ".ps1", ".scr", ".sct", ".shb", ".sys", ".vb",
                ".vbe", ".vbs", ".vsix", ".vxd", ".wsc", ".wsf", ".wsh")
SKIP_ALWAYS = ["__pycache__", "*.pyc", ".pytest_cache", ".test_tmp", "*.egg-info", "node_modules", ".venv*",
               ".hypothesis", ".ipynb_checkpoints", "*.nbz", "*.zip", "*.bak", ".git*"]

# Files and folders at the root of the kit.
ROOT_ITEMS = ["README.md", "SETUP.md", "CODE-GUIDE.md", "WORD-TEMPLATES.md", "CHANGES.md", "setup_nbreport.py",
              "docs", "tools/gen_reference.py"]

# (project folder in python/, what to take from it, extra things to skip)
PROJECTS = [
    ("shared", ["pyproject.toml", "README.md", "pyshared"], []),
    ("pysheet", ["pyproject.toml", "README.md", "LICENSE*", "pysheet"], []),
    ("pyreport", ["pyproject.toml", "README.md", "pyreport", "docs"],
     ["pyreport/editor_web/src", "pyreport/editor_web/scripts", "package*.json"]),   # the built editor (dist/) stays
    ("nbreport", ["pyproject.toml", "README.md", "nbreport", "vscode-extension", "examples"], []),
]


def skipped(rel: str, extra) -> bool:
    """*rel*: a path inside a project. *extra*: paths inside the project ("a/b") or file-name patterns ("*.json")."""
    rel = rel.replace("\\", "/")
    parts = rel.split("/")
    if any(fnmatch.fnmatch(p, pat) for pat in SKIP_ALWAYS for p in parts):
        return True
    for e in extra:
        if "/" in e:
            if rel == e or rel.startswith(e + "/"):
                return True
        elif fnmatch.fnmatch(parts[-1], e):
            return True
    return False


def _arcname(arc_root: str, rel: str, as_text: bool) -> str:
    name = arc_root + "/" + rel.replace("\\", "/")
    # mail-safe: a blocked type travels as readable text (foo.js -> foo.js.txt), restored on setup
    return name + ".txt" if as_text and name.lower().endswith(MAIL_BLOCKED) else name


def add_tree(zf: zipfile.ZipFile, src_root: str, rel: str, arc_root: str, extra=(), as_text: bool = False) -> int:
    """Add the file or folder *rel* (relative to *src_root*) under *arc_root* in the zip; returns the file count."""
    count = 0
    full = os.path.join(src_root, rel)
    if os.path.isfile(full):
        zf.write(full, _arcname(arc_root, rel, as_text))
        return 1
    for dirpath, dirs, files in os.walk(full):
        inner = os.path.relpath(dirpath, src_root)
        dirs[:] = sorted(d for d in dirs if not skipped(os.path.join(inner, d), extra))
        for f in sorted(files):
            r = os.path.join(inner, f)
            if skipped(r, extra):
                continue
            zf.write(os.path.join(dirpath, f), _arcname(arc_root, r, as_text))
            count += 1
    return count


def build(out: str = None, mail_safe: bool = False) -> str:
    """Write the kit zip to *out* and return its path."""
    sys.path.insert(0, os.path.join(PY, "nbreport"))
    import nbreport
    from nbreport import vsix

    suffix = "-mailsafe" if mail_safe else ""
    out = os.path.abspath(out or os.path.join(KIT, "nbreport-kit-%s%s.zip" % (nbreport.__version__, suffix)))
    top = "nbreport-kit"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_zip = out + ".tmp"
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            items = ROOT_ITEMS + (["MAIL-SAFE.md"] if mail_safe else [])
            for rel in items:
                add_tree(zf, KIT, rel, top, as_text=mail_safe)
            if not mail_safe:
                with open(os.path.join(vsix.EXT_DIR, "package.json"), encoding="utf-8") as fh:
                    pkg = json.load(fh)
                vsix_path = vsix.build_vsix(os.path.join(tmp, "%s-%s.vsix" % (pkg["name"], pkg["version"])))
                zf.write(vsix_path, top + "/" + os.path.basename(vsix_path))
            for folder, patterns, extra in PROJECTS:
                root = os.path.join(PY, folder)
                for pattern in patterns:
                    for match in sorted(glob.glob(os.path.join(root, pattern))):
                        add_tree(zf, root, os.path.relpath(match, root), top + "/python/" + folder, extra,
                                 as_text=mail_safe)
            bad = [n for n in zf.namelist() if n.lower().endswith(FORBIDDEN)]
            blocked = [n for n in zf.namelist() if n.lower().endswith(MAIL_BLOCKED)] if mail_safe else []
        if bad:
            os.remove(tmp_zip)
            raise SystemExit("refusing to build: programs or batch files would be included: %s" % bad[:10])
        if blocked:
            os.remove(tmp_zip)
            raise SystemExit("mail-safe build still has mail-blocked files: %s" % blocked[:10])
        os.replace(tmp_zip, out)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", help="the zip to write")
    p.add_argument("--mail-safe", action="store_true",
                   help="carry JavaScript as .js.txt and leave the .vsix out, so Gmail does not block the zip")
    a = p.parse_args(argv)
    path = build(a.out, a.mail_safe)
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    print("Built %s (%d files, %.1f MB)" % (path, len(names), os.path.getsize(path) / 2 ** 20))
    return 0


if __name__ == "__main__":
    sys.exit(main())
