"""Customisable keyboard shortcuts.

Every application action has a stable id.  Defaults follow Excel where an
equivalent exists; users override them in the Shortcuts dialog (stored in
the global settings under ``shortcuts``).
"""

from __future__ import annotations

from typing import Dict, List, Tuple

# id -> (label, default shortcut)
DEFAULT_SHORTCUTS: Dict[str, Tuple[str, str]] = {
    "file.new": ("New workbook", "Ctrl+N"),
    "file.open": ("Open…", "Ctrl+O"),
    "file.save": ("Save", "Ctrl+S"),
    "file.save_as": ("Save as…", "Ctrl+Shift+S"),
    "file.close": ("Quit", "Ctrl+Q"),
    "file.import_csv": ("Import CSV / text\u2026", "Ctrl+Shift+I"),
    "file.import_module": ("Import Python module (.py)\u2026", ""),
    "insert.empty_chart": ("Insert empty chart", ""),
    "insert.textbox": ("Insert text box", ""),
    "insert.background_picture": ("Insert picture behind the cells", ""),
    "insert.comment": ("Add / edit comment", "Shift+F2"),
    "file.export_xlsx": ("Export to Excel (.xlsx)\u2026", ""),
    "file.export_csv": ("Export sheet to CSV\u2026", ""),
    "file.export_html": ("Export to standalone HTML\u2026", ""),
    "edit.undo": ("Undo", "Ctrl+Z"),
    "edit.redo": ("Redo", "Ctrl+Y"),
    "edit.undo_run": ("Undo last script/callback run", "Ctrl+Alt+Z"),
    "edit.redo_run": ("Redo script/callback run", "Ctrl+Alt+Y"),
    "edit.cut": ("Cut", "Ctrl+X"),
    "edit.copy": ("Copy", "Ctrl+C"),
    "edit.paste": ("Paste", "Ctrl+V"),
    "edit.paste_values": ("Paste values only", "Ctrl+Shift+V"),
    "edit.clear": ("Clear contents", "Delete"),
    "edit.clear_all": ("Clear contents and formats", "Ctrl+Shift+Delete"),
    "edit.insert_lines": ("Insert rows / columns", "Ctrl++"),
    "edit.delete_lines": ("Delete rows / columns", "Ctrl+-"),
    "edit.insert_rows": ("Insert rows above", ""),
    "edit.insert_cols": ("Insert columns left", ""),
    "edit.delete_rows": ("Delete rows", ""),
    "edit.delete_cols": ("Delete columns", ""),
    "edit.find": ("Find…", "Ctrl+F"),
    "edit.goto": ("Go to cell…", "Ctrl+G"),
    "edit.select_all": ("Select all", "Ctrl+A"),
    "edit.edit_cell": ("Edit cell", "F2"),
    "edit.multiline_editor": ("Edit in cell editor (multi-line)", "Ctrl+Shift+E"),
    "insert.button": ("Insert button", ""),
    "insert.checkbox": ("Insert checkbox", ""),
    "insert.dropdown": ("Insert dropdown", ""),
    "insert.slider": ("Insert slider", ""),
    "insert.properties": ("Control properties", "Ctrl+Alt+P"),
    "insert.remove": ("Remove control", ""),
    "insert.picture_cell": ("Insert picture in cell", ""),
    "insert.picture_float": ("Insert picture over the sheet", ""),
    "insert.chart": ("Insert chart from selection", "Alt+F1"),
    "chart.refresh": ("Refresh chart", "Ctrl+Alt+R"),
    "chart.window": ("Open chart in window", ""),
    "format.bold": ("Bold", "Ctrl+B"),
    "format.italic": ("Italic", "Ctrl+I"),
    "format.underline": ("Underline", "Ctrl+U"),
    "format.merge": ("Merge cells", "Ctrl+M"),
    "format.unmerge": ("Unmerge cells", "Ctrl+Shift+M"),
    "format.number": ("Number format…", "Ctrl+1"),
    "format.conditional": ("Conditional formatting", ""),
    "format.reset_height": ("Reset row height", ""),
    "format.reset_width": ("Reset column width", ""),
    "type.value": ("Cell type: Value", "Ctrl+Alt+1"),
    "type.formula": ("Cell type: Formula", "Ctrl+Alt+2"),
    "type.script": ("Cell type: Script", "Ctrl+Alt+3"),
    "type.latex": ("Cell type: LaTeX", "Ctrl+Alt+4"),
    "type.parallel": ("Toggle parallel-safe formula", ""),
    "python.run": ("Run (initialise definitions)", "F5"),
    "python.run_script": ("Run script cell", "Ctrl+Shift+Return"),
    "python.calc_now": ("Calculate now", "F9"),
    "python.recalc_all": ("Recalculate all", "Ctrl+Alt+F9"),
    "python.cancel": ("Cancel calculation", "Ctrl+Pause"),
    "python.restart": ("Restart Python session", "Ctrl+Shift+F5"),
    "python.module_paths": ("Module search paths\u2026", ""),
    "python.new_module": ("New embedded module\u2026", ""),
    "python.code_window": ("Open code in new window", ""),
    "python.console": ("Focus console input", "Ctrl+Shift+P"),
    "sheet.new": ("New sheet", "Shift+F11"),
    "sheet.next": ("Next sheet", "Ctrl+PgDown"),
    "sheet.prev": ("Previous sheet", "Ctrl+PgUp"),
    "view.console": ("Show console", "Ctrl+`"),
    "view.code": ("Show code editor", "Ctrl+Shift+K"),
    "view.cell_editor": ("Show cell editor", ""),
    "view.zoom_in": ("Zoom in", "Ctrl+Alt+="),
    "view.zoom_out": ("Zoom out", "Ctrl+Alt+-"),
    "view.zoom_reset": ("Zoom to 100%", "Ctrl+0"),
    "view.undo_history": ("Show undo history", ""),
    "view.value": ("View value in window", "Ctrl+Alt+V"),
    "view.charts": ("Show charts panel", ""),
}


def effective_shortcuts(overrides: Dict[str, str]) -> Dict[str, str]:
    out = {aid: default for aid, (_, default) in DEFAULT_SHORTCUTS.items()}
    for aid, seq in (overrides or {}).items():
        if aid in out and isinstance(seq, str):
            out[aid] = seq
    return out


def conflicts(mapping: Dict[str, str]) -> List[Tuple[str, str, str]]:
    seen: Dict[str, str] = {}
    out = []
    for aid, seq in mapping.items():
        if not seq:
            continue
        norm = seq.replace(" ", "").lower()
        if norm in seen:
            out.append((seq, seen[norm], aid))
        else:
            seen[norm] = aid
    return out
