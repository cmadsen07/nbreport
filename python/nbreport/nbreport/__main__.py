"""``python -m nbreport <command>``: new, tour, export, references, template, paste, add-data, annotate, sketch, extract, pack, unpack."""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional


def main(argv: Optional[List[str]] = None) -> int:
    """The command line: python -m nbreport COMMAND ....

    Builds the argument parser (one sub-command per task: new, export, tour, template, references, paste,
    add-data, annotate, sketch, extract, pack, unpack, vscode, install-extension, restore-js), runs the command
    and returns the exit code (0 ok, 1 error). Any error is printed as one line ("nbreport: <reason>") instead of
    a traceback, because the commands usually run in a VS Code task terminal (NBREPORT_DEBUG=1 shows it).
    """
    p = argparse.ArgumentParser(prog="python -m nbreport", description="Measurement reports as notebooks.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new", help="create a report folder (notebook, images/, data/, VS Code tasks)")
    s.add_argument("folder")
    s.add_argument("--title")
    s.add_argument("--template", help="the template profile for the report (front matter template:)")
    s = sub.add_parser("export", help="the notebook as a Word document through the template (and PDF)")
    s.add_argument("notebook")
    s.add_argument("--profile", help="template profile name (from PyReport) or a profile .json")
    s.add_argument("--pdf", action="store_true", help="also make a PDF through Word")
    s.add_argument("--out", help="output file without extension (default: next to the notebook)")
    s = sub.add_parser("tour", help="create the feature tour: a report that uses and explains every feature")
    s.add_argument("folder", nargs="?", default="nbreport-tour")
    s.add_argument("--template", help="the template profile for the tour (front matter template:)")
    s = sub.add_parser("testsuite", help="create the manual test suite: test reports, Word templates, a checklist "
                                         "and a results sheet")
    s.add_argument("folder", nargs="?", default="nbreport-tests")
    s.add_argument("--export-all", action="store_true",
                   help="run, save and export every test notebook of an existing suite folder (cells that end with "
                        "an error don't stop the run); messages go to export-log.txt")
    s.add_argument("--no-run", action="store_true",
                   help="with --export-all: export the notebooks as they were saved, without running them")
    s = sub.add_parser("template", help="make a template profile from a Word document with {{title}}, {{body}} … placeholders")
    s.add_argument("document", nargs="?", help="the Word document (.docx/.dotx); leave out with --list")
    s.add_argument("--name", help="the profile's name (default: the file name)")
    s.add_argument("--default", action="store_true", help="use this profile when a report names no template")
    s.add_argument("--keep-content", action="store_true",
                   help="keep the document's text after the first Heading 1 (the report goes at the end)")
    s.add_argument("--no-check", action="store_true", help="do not write the check document")
    s.add_argument("--list", action="store_true", help="list the template profiles")
    s.add_argument("--set-default", metavar="NAME", help="make an existing profile the default")
    s = sub.add_parser("references", help="list the report's references (front matter references: or references.yaml/.bib)")
    s.add_argument("notebook")
    s.add_argument("--json", action="store_true", help="as JSON (for the VS Code extension)")
    s.add_argument("--front-stdin", action="store_true", help="read the front matter from stdin (unsaved editor text)")
    s = sub.add_parser("paste", help="save the picture on the clipboard as images/<name>.png in a report folder")
    s.add_argument("folder", help="the report folder")
    s.add_argument("name")
    s = sub.add_parser("add-data", help="pick files and copy them into the report's data/ folder")
    s.add_argument("folder", help="the report folder")
    s.add_argument("files", nargs="*")
    s = sub.add_parser("annotate", help="draw arrows, boxes, text, blur … on a picture (the original is kept)")
    s.add_argument("picture")
    s = sub.add_parser("sketch", help="draw a new sketch into a PNG file")
    s.add_argument("picture")
    s = sub.add_parser("extract", help="pictures pasted into the notebook become files in images/")
    s.add_argument("notebook")
    s = sub.add_parser("pack", help="zip a report folder into one .nbz file")
    s.add_argument("folder")
    s.add_argument("--out")
    s = sub.add_parser("unpack", help="restore a packed .nbz report")
    s.add_argument("packed")
    s.add_argument("--dest")
    s = sub.add_parser("vscode", help="(re)write a report's VS Code tasks and settings, with this Python")
    s.add_argument("folder")
    s = sub.add_parser("install-extension", help="install the VS Code extension (live @fig:x numbers in notebooks)")
    s.add_argument("--vsix-only", metavar="FILE", help="only build the .vsix package into FILE")
    s.add_argument("--vsix", metavar="FILE", help="install this .vsix (e.g. from the kit) instead of building one")
    s.add_argument("--ext-dir", metavar="FOLDER", help="build from this extension-source folder (the kit's vscode-extension)")
    s = sub.add_parser("restore-js", help="rename *.js.txt back to *.js in a folder (the mail-safe kit ships JavaScript this way)")
    s.add_argument("folder")
    a = p.parse_args(argv)

    from . import files

    try:
        if a.cmd == "new":
            print("Created %s" % files.new_report(a.folder, a.title, template=a.template))
        elif a.cmd == "export":
            from .export import export

            written, log = export(a.notebook, a.out, a.profile, pdf=a.pdf)
            for line in log:
                print(line)
            for path in written:
                print("Wrote %s" % path)
        elif a.cmd == "testsuite":
            from . import testsuite

            if a.export_all:
                path, lines = testsuite.export_all(a.folder, run=not a.no_run)
                print("\n".join(lines))
                print("Wrote %s" % path)
            else:
                written = testsuite.new_testsuite(a.folder)
                print("Created the test suite in %s (%d notebooks)" % (
                    os.path.abspath(a.folder), sum(1 for w in written if w.endswith(".ipynb"))))
                print("Start with MANUAL-TESTS.md; record results in %s" % os.path.basename(written[-1]))
        elif a.cmd == "tour":
            from .tour import new_tour

            path = new_tour(a.folder, a.template)
            print("Created %s" % path)
            print("Open the folder in VS Code (code %s), open report.ipynb, select the kernel and Run All."
                  % os.path.dirname(path))
        elif a.cmd == "template":
            from . import wordtemplate as T

            if a.set_default:
                from pyreport.export.profile import list_profiles

                if a.set_default not in [p.name for p in list_profiles()]:
                    raise T.TemplateError("no template profile %r (see --list)" % a.set_default)
                T.set_default(a.set_default)
                print("Default template profile: %s" % a.set_default)
            if a.document:
                prof, rep, check = T.make_profile(a.document, a.name, a.keep_content, a.default, not a.no_check)
                print("\n".join(T.summary(prof, rep, check)))
            if a.list or not (a.document or a.set_default):
                print("\n".join(T.list_lines()))
        elif a.cmd == "references":
            import json

            from .references import notebook_references

            front = sys.stdin.read() if a.front_stdin else None
            data = notebook_references(a.notebook, front)
            if a.json:
                sys.stdout.write(json.dumps(data))
            else:
                for w in data["warnings"]:
                    print("warning: " + w)
                for r in data["references"]:
                    print("@%s  %s" % (r["key"], r["text"]))
                if not data["references"]:
                    print("No references: add references: to the front matter or a references.yaml / .bib file "
                          "next to the notebook")
        elif a.cmd in ("paste", "add-data"):
            from . import inputs

            os.chdir(a.folder)  # paths in the report are relative to its folder
            if a.cmd == "paste":
                pic = inputs.picture(a.name, replace=False)
                rel = pic.path.replace(os.sep, "/")
                print("Saved %s" % rel)
                print("Use it in a code cell:  picture(%r)   or in a Markdown cell:  ![Caption](%s)" % (a.name, rel))
            else:
                added = inputs.add_data(*a.files)
                print(added if isinstance(added, str) else repr(added))
        elif a.cmd == "annotate":
            if files.annotate(a.picture):
                print("Annotated %s (original kept as %s)" % (a.picture, files.annotation_paths(a.picture)[0]))
        elif a.cmd == "sketch":
            if files.new_sketch(a.picture):
                print("Drew %s" % a.picture)
        elif a.cmd == "extract":
            done = files.extract_attachments(a.notebook)
            print("\n".join("Saved %s" % d for d in done) or "No pasted pictures in the notebook")
        elif a.cmd == "pack":
            print("Packed %s" % files.pack(a.folder, a.out))
        elif a.cmd == "unpack":
            folder = files.unpack(a.packed, a.dest)
            files.write_vscode(folder)  # this computer's Python for the notebook and the tasks
            print("Unpacked into %s" % folder)
        elif a.cmd == "vscode":
            for path in files.write_vscode(a.folder):
                print("Wrote %s" % path)
            print("Python for this report: %s" % sys.executable)
        elif a.cmd == "install-extension":
            from . import vsix

            if a.vsix_only:
                print("Built %s" % vsix.build_vsix(a.vsix_only, ext_dir=a.ext_dir))
            else:
                print(vsix.install(vsix=a.vsix, ext_dir=a.ext_dir))
                print("Installed. Reload VS Code (Command Palette ▸ Developer: Reload Window) to use it.")
        elif a.cmd == "restore-js":
            done = files.restore_js(a.folder)
            print("Restored %d JavaScript file(s) in %s" % (done, a.folder) if done
                  else "No *.js.txt files to restore in %s" % a.folder)
    except Exception as exc:  # report the reason in the VS Code terminal, not a traceback
        if os.environ.get("NBREPORT_DEBUG"):
            raise
        print("nbreport: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
