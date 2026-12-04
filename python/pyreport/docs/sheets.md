# Sheet figures

A sheet figure shows part of a PySheet (`.pysheet`) or Excel (`.xlsx`) workbook in the report: a range of cells as a table, or a chart as a picture. A copy of the workbook is stored inside the `.pyreport`.

## Inserting

1. **Insert ▸ Sheet figure…** (or `/sheet`) and pick the workbook. An `.xlsx` added as a data file can also become a sheet figure.
2. In the dialog:
   - **Sheet**: which sheet.
   - **Show: Cells** with a **Range** such as `A1:F30`. Empty means the sheet's print area, or everything used. *Whole sheet* fills in the used range.
   - **Show: Chart**: one of the sheet's charts (listed with its title and position).
   - **Export as**: *Table* (a Word table) or *Picture*. Charts are always pictures.
   - **Caption** and **Label** (`tbl:name` for tables, `fig:name` for pictures).
   - The preview shows the result; warnings appear under it.
3. **OK** inserts the figure.

Double-click the figure later to change the sheet, range, chart or export type. The dialog's *Replace workbook…* swaps in another file.

## In the editor

- The whole sheet is drawn in a frame with column letters and row numbers, as in a spreadsheet. The figure's range is outlined in blue; the rest is dimmed.
- **Drag** inside the frame (or scroll) to pan around the sheet.
- Values look as in the workbook: number formats, fonts, colours, fills, borders, alignment, merged cells and column widths.
- Charts of the sheet are shown under the grid.
- Very large sheets are cut to the first 500 rows and 60 columns in the editor, with a note; the export is not affected.

## Values, never recalculated

PyReport shows the values saved in the workbook and never recalculates it:

- `.pysheet`: PySheet's last calculated results.
- `.xlsx`: the values Excel saved with the file.

If the workbook was saved without calculating (formulas without a saved result), a warning appears under the figure and in the export log. Open the workbook (see below), recalculate and save.

## Charts

- **PySheet charts** are shown from the picture PySheet saved with the workbook. A chart that was never calculated shows a placeholder.
- **Excel charts** are drawn by Excel itself: when an `.xlsx` with charts is added or changed, PyReport asks a hidden Excel, in the background, to export each chart as a picture (this takes a few seconds). The pictures are stored in the `.pyreport`, so they are there later even without Excel. Without Excel, a placeholder with a warning is shown.

## Editing the workbook

Click **Edit workbook** on the figure (or in its dialog):

- The stored workbook is written to a private work folder and opened in **PySheet** (for `.pysheet`) or in the program Windows uses for `.xlsx` (normally **Excel**).
- Edit and **save** there as usual. Every save is copied back into the report: the figure is redrawn and the report is marked as changed. Remember to save the report too.
- Closing the report while a workbook is still open there asks first, because saves after that are not copied back.
- PySheet is found through the `pysheet_executable` setting, then `PySheet.exe` next to PyReport, then (when PyReport runs from source) `python -m pysheet`.

## Reading values from code

`workbook(name)` gives the cached values of a workbook shown as a figure, by the figure's label or the workbook's file name (with or without extension):

```python
lab = workbook("tbl:lab")          # or workbook("lab-results.xlsx"), workbook("lab-results")
lab["B2"]                          # a cell of the figure's sheet
lab["Results!C2"]                  # a cell of any sheet
lab["'Raw data'!A1"]               # sheet names with spaces in quotes
lab.range("A1:C5", header=True)    # a DataFrame (a list of rows without Pandas)
lab.table()                        # the figure's own range, first row as the header
lab.sheets                         # sheet names
```

Values are numbers, text, `True`/`False`, or ISO date strings. Empty cells give `None`.

## In Word

- **As a table** (up to about 400 cells): a native, editable Word table with the workbook's look: merged cells, fills, fonts, colours, borders, alignment and column widths (scaled to fit the page). A range with no cell borders gets the template's table style instead.
- **As a picture**, or a table with more than 400 cells: a 300 dpi picture of the range as Excel would print it (the export log notes the switch).
- **Charts**: the chart's picture.
- Captions are numbered as tables or figures and can be referenced.
