"""Small workbooks for the sheet-figure tests (and the M8 demo)."""

from __future__ import annotations

import datetime as dt
import io
import os
import tempfile


def xlsx_bytes(chart: bool = True, formula: bool = True) -> bytes:
    import openpyxl
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Results"
    rows = [("Parameter", "Value", "Unit"), ("Gain", 19.634, "dB"), ("Return loss", -14.2, "dB"),
            ("Noise figure", 1.83, "dB"), ("Supply current", 0.1234, "A")]
    for r, row in enumerate(rows, start=1):
        for c, v in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=v)
    for c in range(1, 4):
        ws.cell(row=1, column=c).font = Font(bold=True, color="FFFFFF")
        ws.cell(row=1, column=c).fill = PatternFill("solid", fgColor="1F4E79")
        ws.cell(row=1, column=c).border = Border(bottom=Side("medium", color="000000"))
    for r in range(2, 6):
        ws.cell(row=r, column=2).number_format = "0.00"
    ws["A7"] = "Measured on"
    ws["B7"] = dt.datetime(2026, 11, 20)
    ws["B7"].number_format = "yyyy-mm-dd"
    ws.merge_cells("A9:C9")
    ws["A9"] = "All values at 25 °C"
    ws["A9"].alignment = Alignment(horizontal="center")
    ws["A9"].font = Font(italic=True)
    if formula:
        ws["A8"] = "Sum"
        ws["B8"] = "=SUM(B2:B5)"
    ws.column_dimensions["A"].width = 18
    ws.print_area = "A1:C5"
    if chart:
        ch = LineChart()
        ch.title = "Gain chart"
        ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=5), titles_from_data=True)
        ws.add_chart(ch, "E2")
    other = wb.create_sheet("Raw data")
    for k in range(1, 31):
        other.cell(row=k, column=1, value=k * 0.1)
        other.cell(row=k, column=2, value=(k * 0.1) ** 2)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def pysheet_bytes(uncalculated: bool = False) -> bytes:
    """A PySheet workbook with values, a cached formula result, styles, a merge and a chart."""
    from pyshared.kernel.values import ImageValue
    from pysheet.core import commands as C
    from pysheet.core.cell import CalcState, CellContent, CellType
    from pysheet.core.workbook import Workbook
    from pysheet.persistence.workbook_file import save_workbook

    from pyreport.pictures import blank_png

    wb = Workbook()
    stack = C.UndoStack(wb)
    sid = wb.sheets[0].id
    stack.push(C.RenameSheet(sid, "Budget"))
    stack.push(C.SetContents([
        ((sid, 0, 0), CellContent(CellType.VALUE, value="Item")),
        ((sid, 0, 1), CellContent(CellType.VALUE, value="Cost")),
        ((sid, 1, 0), CellContent(CellType.VALUE, value="PCB")),
        ((sid, 1, 1), CellContent(CellType.VALUE, value=120.5)),
        ((sid, 2, 0), CellContent(CellType.VALUE, value="Parts")),
        ((sid, 2, 1), CellContent(CellType.VALUE, value=80.0)),
        ((sid, 3, 0), CellContent(CellType.VALUE, value="Total")),
        ((sid, 3, 1), CellContent(CellType.FORMULA, "cell('B2') + cell('B3')")),
        ((sid, 0, 4), CellContent(CellType.FORMULA, "plot()")),
    ]))
    stack.push(C.SetStyle([(sid, 0, 0), (sid, 0, 1)], {"bold": True, "background": "#ddeeff"}))
    stack.push(C.SetStyle([(sid, 3, 1)], {"number_format": ".2f"}))
    stack.push(C.Merge(sid, (5, 0, 5, 1)))
    stack.push(C.SetContents([((sid, 5, 0), CellContent(CellType.VALUE, value="Prices without VAT"))]))
    stack.push(C.SetFlags([((sid, 0, 4), {"chart": {"width": 200, "height": 120, "anchor": [0, 4], "title": "Costs"}})]))
    if not uncalculated:
        wb.put_result((sid, 3, 1), 200.5, None, CalcState.FRESH)
        wb.put_result((sid, 0, 4), ImageValue(blank_png(200, 120), "png", 200, 120), None, CalcState.FRESH)
    fd, path = tempfile.mkstemp(suffix=".pysheet")
    os.close(fd)
    try:
        save_workbook(wb, path)
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)
