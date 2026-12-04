"""The CSV import wizard: PySheet's, without its spreadsheet destination."""

from __future__ import annotations

from PySide6.QtWidgets import QGroupBox

from pysheet.gui.import_dialog import ImportCsvDialog


class CsvImportDialog(ImportCsvDialog):
    """Encoding, delimiter, decimal and thousands separators, header, skipped lines, dates and column
    types with a live preview.  The settings are stored with the file, so ``data(name)`` reads it the same way."""

    def __init__(self, path: str, parent=None):
        super().__init__(path, "A1", parent)
        for box in self.findChildren(QGroupBox):
            if box.title() == "Destination":
                box.hide()
        self.ok_button.setText("Store in the document")
