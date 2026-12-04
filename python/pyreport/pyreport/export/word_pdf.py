"""PDF through Word (SPEC §10.3), in a helper process so a stuck Word never freezes the app.

    python -m pyreport.export.word_pdf <input.docx> <output.pdf> [--no-save-docx]

Word opens the DOCX invisibly, updates every field (body, headers, footers,
text boxes) and the tables of contents twice, saves the DOCX (so it carries
the updated numbers too) and exports a PDF with bookmarks from the headings.
Exit code 0 on success; the last stderr line is the error otherwise.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Optional

WD_EXPORT_PDF = 17
WD_EXPORT_OPTIMIZE_PRINT = 0
WD_EXPORT_HEADING_BOOKMARKS = 1
WD_DO_NOT_SAVE = 0
WD_ALERTS_NONE = 0


class WordError(RuntimeError):
    """Word could not open, update or save the document as PDF."""
    pass


def word_available() -> bool:
    """True on Windows when Word is installed (registry Word.Application) and pywin32 is importable."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CurVer"):
            pass
    except OSError:
        return False
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        return False
    return True


def _update_all_fields(doc) -> None:
    """Update every field in every part of the document (body, headers, footers, text boxes) and every table of
    contents, twice so page numbers settle.
    """
    for _ in range(2):  # twice: page numbers in the TOC settle after the first pass
        for story in doc.StoryRanges:
            rng = story
            while rng is not None:
                rng.Fields.Update()
                try:
                    rng = rng.NextStoryRange
                except Exception:
                    rng = None
        for toc in doc.TablesOfContents:
            toc.Update()


def convert(docx_path: str, pdf_path: str, save_docx: bool = True) -> None:
    """Run in the helper process: Word updates fields, saves, exports the PDF."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    word = None
    doc = None
    try:
        word = win32com.client.DispatchEx("Word.Application")  # a private Word instance
        word.Visible = False
        word.DisplayAlerts = WD_ALERTS_NONE
        try:
            word.Options.UpdateFieldsAtPrint = False
            word.Options.UpdateLinksAtOpen = False
        except Exception:
            pass
        doc = word.Documents.Open(os.path.abspath(docx_path), ConfirmConversions=False, ReadOnly=False,
                                  AddToRecentFiles=False, Visible=False, NoEncodingDialog=True)
        _update_all_fields(doc)
        if save_docx:
            doc.Save()
        doc.ExportAsFixedFormat(os.path.abspath(pdf_path), WD_EXPORT_PDF, OpenAfterExport=False,
                                OptimizeFor=WD_EXPORT_OPTIMIZE_PRINT, CreateBookmarks=WD_EXPORT_HEADING_BOOKMARKS,
                                DocStructureTags=True, BitmapMissingFonts=True, UseISO19005_1=False)
    finally:
        if doc is not None:
            try:
                doc.Close(WD_DO_NOT_SAVE)
            except Exception:
                pass
        if word is not None:
            try:
                word.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def convert_in_helper(docx_path: str, pdf_path: str, save_docx: bool = True, timeout: float = 300.0,
                      python: Optional[str] = None) -> None:
    """Run :func:`convert` in a separate process (raises WordError)."""
    from .helper import command, environment

    cmd = command("word_pdf", [docx_path, pdf_path] + ([] if save_docx else ["--no-save-docx"]), python)
    kwargs = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    env = environment()
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, **kwargs)
    except subprocess.TimeoutExpired:
        raise WordError("Word did not finish within %d s. Close any Word dialog and try again." % timeout) from None
    except OSError as exc:
        raise WordError("cannot start the Word helper: %s" % exc) from None
    if res.returncode != 0:
        lines = [l for l in (res.stderr or "").strip().splitlines() if l.strip()]
        raise WordError(lines[-1] if lines else "Word failed (exit code %d)" % res.returncode)
    if not os.path.isfile(pdf_path):
        raise WordError("Word did not write %s" % pdf_path)


def main(argv=None) -> int:
    """Command line of the PDF helper process: python -m pyreport.export.word_pdf input.docx output.pdf
    [--no-save-docx]; exit code 0 ok, 1 Word failed, 2 usage.
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    save = "--no-save-docx" not in argv
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.stderr.write("usage: python -m pyreport.export.word_pdf input.docx output.pdf [--no-save-docx]\n")
        return 2
    try:
        convert(args[0], args[1], save)
    except Exception as exc:
        sys.stderr.write("Word could not convert the document: %s\n" % exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
