"""Exporting a report notebook to DOCX (through a PyReport template profile) and PDF (through Word)."""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from .convert import convert


class ExportFailed(RuntimeError):
    """The export could not be done: no such template profile, several profiles and none chosen, the template
    unreadable, or Word failed to make the PDF. (Errors *in* the document, such as a reference to a missing
    label, don't raise this: they are in the returned log and the document is still written.)
    """
    pass


def find_profile(name: Optional[str], front_matter_template: Optional[str] = None, sample: bool = True):
    """A template profile: a profile .json path, a profile name from PyReport's profiles, or the sample template
    (with *sample* False: None instead of writing the sample template).
    """
    from pyreport.export.profile import Profile, list_profiles, profiles_dir

    want = name or front_matter_template
    if want and os.path.isfile(want) and want.lower().endswith(".json"):
        return Profile.load(want)
    profiles = list_profiles(profiles_dir())
    if want:
        for p in profiles:
            if p.name.lower() == str(want).lower():
                return p
        raise ExportFailed("no template profile %r (profiles: %s). Make one from a Word document with "
                           "`python -m nbreport template <file.docx>`, or give the path of a profile .json" % (want, ", ".join(p.name for p in profiles) or "none"))
    if len(profiles) == 1:
        return profiles[0]
    if profiles:
        from .wordtemplate import default_profile_name

        default = default_profile_name()
        for p in profiles:
            if p.name == default:
                return p
        raise ExportFailed("several template profiles exist (%s): choose one with `template:` in the front matter, "
                           "--profile, or make one the default (python -m nbreport template --set-default NAME)"
                           % ", ".join(p.name for p in profiles))
    if not sample:
        return None
    from pyreport.export.sample_template import build_sample_template

    folder = os.path.join(profiles_dir(), "nbreport-sample")
    os.makedirs(folder, exist_ok=True)
    return build_sample_template(os.path.join(folder, "Sample report.dotx"))


def numbering_of(meta: Dict[str, Any]) -> Dict[str, Any]:
    """The caption words and chapter numbering the export will use for a notebook with front matter *meta*
    (its template profile's ``numbering``), for the VS Code extension: ``{"formats": {"fig": "Fig. {n}", ...},
    "chapters": False}``. The default words when the profile can't be found (the export says why).
    """
    from pyreport.export.profile import DEFAULT_NUMBERING
    from pyreport.model.structure import DEFAULT_FORMATS

    formats = dict(DEFAULT_FORMATS)
    chapters = bool(DEFAULT_NUMBERING.get("chapters"))
    template = meta.get("template") if isinstance(meta.get("template"), str) else None
    try:
        prof = find_profile(None, template, sample=False)
    except Exception:  # ExportFailed, a broken profile file
        prof = None
    if prof is not None:
        formats.update(prof.numbering_formats())
        chapters = bool(prof.numbering.get("chapters"))
    return {"formats": formats, "chapters": chapters}


def export(nb_path: str, out_base: Optional[str] = None, profile: Optional[str] = None, pdf: bool = False,
           docx: bool = True) -> Tuple[List[str], List[str]]:
    """Write ``<out_base>.docx`` and/or ``.pdf``; returns (written files, log lines)."""
    from pyreport.export.docx_writer import ExportError, export_docx

    import dataclasses

    from .convert import front_matter, read_notebook

    meta = front_matter(read_notebook(nb_path))
    prof = find_profile(profile, meta.get("template") if isinstance(meta.get("template"), str) else None)
    # the reference list's heading is part of the document (numbered like the other chapters)
    conv = convert(nb_path, bibliography_heading=prof.bibliography_heading)
    prof = dataclasses.replace(prof, bibliography_heading=None)
    base = out_base or os.path.splitext(os.path.abspath(nb_path))[0]
    log_lines = ["warning: " + w for w in conv.warnings]
    tmpdir = tempfile.mkdtemp(prefix="nbreport-")
    tmp = os.path.join(tmpdir, "report.docx")
    written = []
    try:
        try:
            log = export_docx(conv.bundle, prof, tmp)
        except ExportError as exc:
            raise ExportFailed(str(exc)) from None
        log_lines += ["%s: %s" % (level, message) for level, message in log.entries]
        os.makedirs(os.path.dirname(base) or ".", exist_ok=True)
        if pdf:
            from pyreport.export.word_pdf import WordError, convert_in_helper, word_available

            if not word_available():
                raise ExportFailed("the PDF is made by Microsoft Word, which is not available here")
            try:
                convert_in_helper(tmp, base + ".pdf", save_docx=True)
            except WordError as exc:
                raise ExportFailed("Word could not make the PDF: %s" % exc) from None
            written.append(base + ".pdf")
        if docx:
            shutil.copyfile(tmp, base + ".docx")
            written.insert(0, base + ".docx")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return written, log_lines
