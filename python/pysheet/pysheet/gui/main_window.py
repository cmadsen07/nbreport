"""Main application window."""

from __future__ import annotations

import os
from typing import Callable, Dict, Optional, Tuple

from PySide6.QtCore import QByteArray, QModelIndex, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFontComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTabBar,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from pysheet import __version__
from pysheet.app.logs import log
from pysheet.app.controller import EditError, WorkbookController
from pysheet.app.settings import AppSettings
from pysheet.calculation.engine import (
    CancelUnresponsiveEvent,
    ConsoleEvent,
    HistoryEvent,
    NotInitializedError,
    NotTrustedError,
    ProgressEvent,
    RunDoneEvent,
    RuntimeEvent,
    ScriptDoneEvent,
    StatusEvent,
)
from pysheet.core import events as ev
from pysheet.core.cell import CalcState, CellType
from pysheet.core.controls import control_of, control_value, dropdown_options, has_code
from pysheet.core.formatting import PRESETS, compact
from pysheet.core.parsing import edit_text
from pysheet.kernel.addressing import AddressError, format_cell, parse_ref
from pysheet.persistence.workbook_file import WorkbookFileError
from pyshared.runtime.process import WorkerStartError
from pysheet.security.trust import TrustStore

from .dialogs import ControlDialog, EnvironmentDialog, FindDialog, ShortcutsDialog
from .undo_view import UndoHistoryPanel
from .code_editor import CodeEditor, CodePane
from .code_views import CellEditorDock, CodeDock, CodeDocumentStore
from .console import ConsolePanel
from .charts import ChartOverlayManager, ChartsPanel, ChartWindow, InsertChartDialog, save_chart_png
from .docks import DetailsView, FormulaBar
from .grid import SheetView
from .shortcuts import effective_shortcuts
from .spreadsheet_model import SheetModel

KIND_LABELS = {CellType.VALUE: "Value", CellType.FORMULA: "Formula", CellType.SCRIPT: "Script", CellType.LATEX: "LaTeX"}
FILE_FILTER = "PySheet workbooks (*.pysheet);;All files (*)"


class _EngineBridge(QObject):
    """Marshals worker-thread notifications onto the GUI thread."""

    wake = Signal()


class BackgroundWriter(QObject):
    """Runs file writes one at a time on a worker thread and reports each
    result on the GUI thread (signal ``done(kind, job, error)``)."""

    _finished = Signal(str, object, object)
    done = Signal(str, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        import queue
        import threading

        self._queue: "queue.Queue" = queue.Queue()
        self._pending = 0
        self._finished.connect(self._on_finished)   # queued: emitted from the worker
        self._thread = threading.Thread(target=self._loop, name="pysheet-writer", daemon=True)
        self._thread.start()

    @property
    def busy(self) -> bool:
        return self._pending > 0

    def submit(self, kind: str, job, fn) -> None:
        self._pending += 1
        self._queue.put((kind, job, fn))

    def _loop(self) -> None:
        while True:
            kind, job, fn = self._queue.get()
            error = None
            try:
                fn()
            except BaseException as exc:  # reported to the user on the GUI thread
                error = exc
            self._finished.emit(kind, job, error)

    def _on_finished(self, kind, job, error) -> None:
        self._pending -= 1
        self.done.emit(kind, job, error)

    def wait(self, timeout: float = 600.0) -> bool:
        """Process events until every submitted write has been reported."""
        import time as _time

        deadline = _time.monotonic() + timeout
        while self._pending > 0 and _time.monotonic() < deadline:
            QApplication.processEvents()
            _time.sleep(0.005)
        return self._pending == 0


class MainWindow(QMainWindow):
    def __init__(self, settings: Optional[AppSettings] = None, trust_store: Optional[TrustStore] = None,
                 recovery=None, check_recovery: bool = True):
        super().__init__()
        from pysheet.app.recovery import RecoveryManager

        self.recovery = recovery or RecoveryManager()
        self._recovery_wb_id = None
        self.settings = settings or AppSettings()
        self.bridge = _EngineBridge()
        self.bridge.wake.connect(self._pump, Qt.QueuedConnection)
        self._wake_pending = False
        self.controller = WorkbookController(self.settings, trust_store or TrustStore(), notify=self._notify)
        self.controller.subscribe(lambda what: self._attach())
        self.current_sheet_id: Optional[str] = None
        self.model: Optional[SheetModel] = None
        self._clip: Optional[Tuple[str, list, list]] = None
        self.actions: Dict[str, QAction] = {}
        self.find_dialog: Optional[FindDialog] = None
        self._updating_toolbar = False

        self.setAcceptDrops(True)
        self._build_ui()
        self._build_actions()
        self._apply_shortcuts()
        self._attach()
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._pump)
        self._timer.start()
        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self.autosave_now)
        self._apply_autosave_interval()
        if check_recovery:
            QTimer.singleShot(0, self.check_recovery)
        geom = self.settings.get("window_geometry")
        if geom:
            self.restoreGeometry(QByteArray.fromBase64(geom.encode()))
        else:
            self.resize(1280, 820)
        state = self.settings.get("window_state")
        if state:
            self.restoreState(QByteArray.fromBase64(state.encode()))

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.trust_banner = QFrame()
        self.trust_banner.setStyleSheet("QFrame { background: #fff4e5; border-bottom: 1px solid #f0c36d; }")
        tb = QHBoxLayout(self.trust_banner)
        tb.setContentsMargins(10, 6, 10, 6)
        self.trust_label = QLabel()
        self.trust_label.setWordWrap(True)
        trust_btn = QPushButton("Trust and enable Python")
        trust_btn.clicked.connect(self.trust_workbook)
        tb.addWidget(self.trust_label, 1)
        tb.addWidget(trust_btn)
        layout.addWidget(self.trust_banner)

        self.formula_bar = FormulaBar()
        self.formula_bar.editor.set_expand_mode(self.settings.get("formula_bar_expand") or "editing")
        self.formula_bar.committed.connect(self._commit_formula_bar)
        self.formula_bar.committed_fill.connect(self._commit_formula_bar_fill)
        self.formula_bar.editor.textChanged.connect(self._bar_text_changed)
        self.formula_bar.cancelled.connect(self._cancel_formula_bar)
        self.formula_bar.navigate.connect(self.go_to_reference)
        layout.addWidget(self.formula_bar)

        self.view = SheetView()
        self.view.resizeCommitted.connect(self._on_resize_committed)
        self.view.clearRequested.connect(lambda formats: self.clear_selection(formats))
        self.overlays = ChartOverlayManager(self, self.view)
        self.background_editor = None   # BackgroundEditFrame while a background picture is moved / resized
        for signal in (self.view.verticalScrollBar().valueChanged, self.view.horizontalScrollBar().valueChanged,
                       self.view.horizontalHeader().sectionResized, self.view.verticalHeader().sectionResized,
                       self.view.zoomChanged):
            signal.connect(self._sync_background_editor)
        # Saving and recovery snapshots are written on a worker thread.
        self._writer = BackgroundWriter(self)
        self._writer.done.connect(self._write_finished)
        self._save_again = None      # a save requested while another one runs
        self._last_save_ok = True
        self._last_autosave_ok = True
        self._saving_title = False
        self.view.ref_provider = self._reference_target
        self._bar_target = None      # cell being edited in the formula bar
        self._dock_left = 0.0        # when focus last moved from the cell editor to the grid
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self.view.controlActivated.connect(lambda r, c, action, payload: self._guard(
            lambda: self._control_action(r, c, action, payload)))
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._grid_menu)
        self.view.fillRequested.connect(lambda src, dst: self._guard(lambda: self.fill_cells(src, dst)))
        self.view.moveRequested.connect(lambda src, r, c, copy: self._guard(lambda: self.drag_cells(src, r, c, copy)))
        self.view.fillSelectionRequested.connect(lambda text: self._guard(lambda: self.fill_selection(text)))
        for axis, header in (("col", self.view.horizontalHeader()), ("row", self.view.verticalHeader())):
            header.setContextMenuPolicy(Qt.CustomContextMenu)
            header.customContextMenuRequested.connect(lambda pos, ax=axis: self._header_menu(ax, pos))
        self._cut = None             # (sheet id, region, clipboard text) after Cut, until pasted
        self.view.cutCancelled.connect(self._clear_cut)
        layout.addWidget(self.view, 1)

        tabs_row = QHBoxLayout()
        tabs_row.setContentsMargins(4, 0, 4, 2)
        self.tabs = QTabBar()
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.setShape(QTabBar.RoundedSouth)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabMoved.connect(self._tab_moved)
        self.tabs.tabBarDoubleClicked.connect(lambda i: self.rename_sheet(i))
        self.tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._tab_menu)
        add = QToolButton()
        add.setText("+")
        add.setToolTip("New sheet")
        add.clicked.connect(self.new_sheet)
        tabs_row.addWidget(self.tabs)
        tabs_row.addWidget(add)
        tabs_row.addStretch(1)
        layout.addLayout(tabs_row)
        self.setCentralWidget(central)

        # Docks
        self.console = ConsolePanel()
        self.console.input.submitted.connect(self.run_console)
        self.console.input.completion_provider = lambda text, cb: self.controller.engine.request_completions(
            text, self.current_sheet_id, cb)
        self.console.text.locationActivated.connect(self.navigate_to_location)
        self.console_dock = self._dock("Console", "console", self.console, Qt.BottomDockWidgetArea)
        self.details = DetailsView()
        self.details.locationActivated.connect(self.navigate_to_location)
        self.details.openViewer.connect(self.open_value_viewer)
        self.details_dock = self._dock("Cell details", "details", self.details, Qt.RightDockWidgetArea)
        self.code_store = CodeDocumentStore(lambda: self.controller, self)
        self.code_dock = CodeDock(self, self.code_store, ("global", None))
        self.addDockWidget(Qt.RightDockWidgetArea, self.code_dock)
        self.cell_editor = CellEditorDock(self)
        self.addDockWidget(Qt.RightDockWidgetArea, self.cell_editor)
        self.tabifyDockWidget(self.details_dock, self.code_dock)
        self.tabifyDockWidget(self.code_dock, self.cell_editor)
        self.cell_editor.hide()
        self.undo_panel = UndoHistoryPanel(lambda: self.controller.stack)
        self.undo_dock = self._dock("Undo history", "undo", self.undo_panel, Qt.RightDockWidgetArea)
        self.charts_panel = ChartsPanel(self)
        self.charts_dock = self._dock("Charts", "charts", self.charts_panel, Qt.RightDockWidgetArea)
        self.charts_dock.visibilityChanged.connect(lambda visible: visible and self.charts_panel.refresh())
        self.tabifyDockWidget(self.undo_dock, self.charts_dock)
        self.details_dock.raise_()
        self.chart_windows = {}
        self.undo_dock.visibilityChanged.connect(lambda visible: visible and self.undo_panel.refresh())
        self.tabifyDockWidget(self.cell_editor, self.undo_dock)
        self.details_dock.raise_()
        self.details_dock.raise_()
        self.resizeDocks([self.console_dock], [160], Qt.Vertical)
        self.resizeDocks([self.details_dock], [380], Qt.Horizontal)

        # Status bar
        sb = self.statusBar()
        self.runtime_label = QToolButton()
        self.runtime_label.setAutoRaise(True)
        self.runtime_label.setToolTip("Click to choose the Python environment")
        self.runtime_label.clicked.connect(lambda: self._guard(self.environment_dialog))
        self.runtime_label.setText("Python: not running")
        self.status_label = QLabel("")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(160)
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        self.cancel_btn = QToolButton()
        self.cancel_btn.setText("Cancel")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel)
        sb.addWidget(self.status_label, 1)
        sb.addPermanentWidget(self.progress)
        sb.addPermanentWidget(self.cancel_btn)
        self.zoom_label = QToolButton()
        self.zoom_label.setAutoRaise(True)
        self.zoom_label.setText("100%")
        self.zoom_label.setToolTip("Zoom (Ctrl + mouse wheel). Click to reset to 100%.")
        self.zoom_label.clicked.connect(lambda: self.view.set_zoom(1.0))
        self.view.zoomChanged.connect(lambda z: self.zoom_label.setText("%d%%" % round(z * 100)))
        sb.addPermanentWidget(self.zoom_label)
        sb.addPermanentWidget(self.runtime_label)

    def _dock(self, title: str, name: str, widget: QWidget, area) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName("dock_" + name)
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(area, dock)
        return dock

    def _act(self, aid: str, text: str, slot: Callable, checkable: bool = False) -> QAction:
        action = QAction(text, self)
        action.setCheckable(checkable)
        action.triggered.connect(lambda checked=False, s=slot: self._guard(s))
        self.actions[aid] = action
        self.addAction(action)
        return action

    def _guard(self, slot: Callable) -> None:
        try:
            slot()
        except EditError as exc:
            QMessageBox.warning(self, "PySheet", str(exc))
        except NotTrustedError:
            self._ask_trust()
        except WorkerStartError as exc:
            QMessageBox.critical(self, "Python could not start", str(exc))

    def _build_actions(self) -> None:
        mb = self.menuBar()
        a = self._act
        # File
        m = mb.addMenu("&File")
        m.addAction(a("file.new", "&New", self.new_workbook))
        m.addAction(a("file.open", "&Open\u2026", self.open_dialog))
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addAction(a("file.save", "&Save", lambda: self.save()))
        m.addAction(a("file.save_as", "Save &as\u2026", lambda: self.save_as()))
        m.addSeparator()
        m.addAction(a("file.import_csv", "Import CSV / text\u2026", self.import_csv))
        m.addAction(a("file.import_module", "Import Python module (.py)\u2026", self.import_module))
        export = m.addMenu("&Export")
        export.addAction(a("file.export_xlsx", "Excel workbook (.xlsx)\u2026", lambda: self.export_dialog("xlsx")))
        export.addAction(a("file.export_csv", "Current sheet as CSV\u2026", lambda: self.export_dialog("csv")))
        export.addAction(a("file.export_html", "Standalone HTML page\u2026", lambda: self.export_dialog("html")))
        m.addSeparator()
        m.addAction(a("file.close", "&Quit", self.close))
        # Edit
        m = mb.addMenu("&Edit")
        m.addAction(a("edit.undo", "&Undo", self.undo))
        m.addAction(a("edit.redo", "&Redo", self.redo))
        m.addAction(a("edit.undo_run", "Undo last script/callback run", lambda: self.controller.stack.undo_group()))
        m.addAction(a("edit.redo_run", "Redo script/callback run", lambda: self.controller.stack.redo_group()))
        m.addSeparator()
        m.addAction(a("edit.cut", "Cu&t", self.cut))
        m.addAction(a("edit.copy", "&Copy", self.copy))
        m.addAction(a("edit.paste", "&Paste", self.paste))
        m.addAction(a("edit.paste_values", "Paste &values", lambda: self.paste(values_only=True)))
        m.addSeparator()
        m.addAction(a("edit.clear", "Clear contents", lambda: self.clear_selection(False)))
        m.addAction(a("edit.clear_all", "Clear contents and formats", lambda: self.clear_selection(True)))
        m.addSeparator()
        m.addAction(a("edit.insert_lines", "&Insert rows / columns", lambda: self._guard(lambda: self.insert_lines(None))))
        m.addAction(a("edit.delete_lines", "&Delete rows / columns", lambda: self._guard(lambda: self.delete_lines(None))))
        m.addAction(a("edit.insert_rows", "Insert rows above", lambda: self._guard(lambda: self.insert_lines("row"))))
        m.addAction(a("edit.insert_cols", "Insert columns left", lambda: self._guard(lambda: self.insert_lines("col"))))
        m.addAction(a("edit.delete_rows", "Delete rows", lambda: self._guard(lambda: self.delete_lines("row"))))
        m.addAction(a("edit.delete_cols", "Delete columns", lambda: self._guard(lambda: self.delete_lines("col"))))
        m.addSeparator()
        m.addAction(a("edit.select_all", "Select all", self.select_all))
        m.addAction(a("edit.find", "&Find\u2026", self.show_find))
        m.addAction(a("edit.goto", "&Go to\u2026", self.goto_dialog))
        m.addSeparator()
        m.addAction(a("edit.preferences", "Preferences\u2026", self.preferences_dialog))
        m.addAction(a("edit.edit_cell", "Edit cell", self.edit_current))
        m.addAction(a("edit.multiline_editor", "Edit in cell editor", self.open_cell_editor))
        # Format
        m = mb.addMenu("&Insert")
        for t, label in (("button", "&Button\u2026"), ("checkbox", "&Checkbox\u2026"), ("dropdown", "&Dropdown\u2026"),
                         ("slider", "&Slider\u2026")):
            m.addAction(a("insert." + t, label, lambda t=t: self.insert_control(t)))
        m.addSeparator()
        m.addAction(a("insert.properties", "Control &properties\u2026", self.edit_control))
        m.addAction(a("insert.remove", "&Remove control", self.remove_control))
        m.addSeparator()
        m.addAction(a("insert.textbox", "&Text box (Markdown, LaTeX, pictures)", lambda: self._guard(self.insert_textbox)))
        m.addAction(a("insert.empty_chart", "&Empty chart", lambda: self._guard(self.insert_empty_chart)))
        m.addAction(a("insert.comment", "&Comment\u2026", lambda: self._guard(self.edit_comment)))
        m.addAction(a("insert.picture_cell", "&Picture in cell\u2026", lambda: self.insert_picture(False)))
        m.addAction(a("insert.picture_float", "Picture &over the sheet\u2026", lambda: self.insert_picture(True)))
        m.addAction(a("insert.background_picture", "Picture &behind the cells\u2026",
                      lambda: self._guard(self.insert_background_picture)))
        m.addAction(a("insert.chart", "C&hart from selection\u2026", self.insert_chart))
        m.addAction(a("chart.refresh", "Refresh chart", lambda: self._chart_action("refresh")))
        m.addAction(a("chart.window", "Open chart in window", lambda: self._chart_action("window")))
        m = mb.addMenu("F&ormat")
        m.addAction(a("format.bold", "&Bold", lambda: self.toggle_style("bold"), checkable=True))
        m.addAction(a("format.italic", "&Italic", lambda: self.toggle_style("italic"), checkable=True))
        m.addAction(a("format.underline", "&Underline", lambda: self.toggle_style("underline"), checkable=True))
        m.addAction(a("format.text_color", "Text colour\u2026", lambda: self.pick_color("color")))
        m.addAction(a("format.fill", "Fill colour\u2026", lambda: self.pick_color("background")))
        align = m.addMenu("Align")
        for key, label in (("left", "Left"), ("center", "Centre"), ("right", "Right"), ("general", "General")):
            align.addAction(a("format.align_" + key, label, lambda k=key: self.set_style({"h_align": None if k == "general" else k})))
        valign = m.addMenu("Vertical align")
        for key, label in (("top", "Top"), ("center", "Middle"), ("bottom", "Bottom")):
            valign.addAction(a("format.valign_" + key, label, lambda k=key: self.set_style({"v_align": k})))
        borders = m.addMenu("Borders")
        for key, label in (("all", "All borders"), ("outer", "Outside borders"), ("bottom", "Bottom border"), ("none", "No borders")):
            borders.addAction(a("format.border_" + key, label, lambda k=key: self.borders(k)))
        m.addAction(a("format.number", "Number format\u2026", self.number_format))
        m.addAction(a("format.conditional", "&Conditional formatting\u2026", lambda: self._guard(self.conditional_formatting)))
        m.addAction(a("format.reset_height", "Reset row height", lambda: self.reset_sizes("row")))
        m.addAction(a("format.reset_width", "Reset column width", lambda: self.reset_sizes("col")))
        m.addSeparator()
        m.addAction(a("format.merge", "&Merge cells", self.merge))
        m.addAction(a("format.unmerge", "Unmerge cells", self.unmerge))
        disp = m.addMenu("Object display")
        disp.addAction(a("format.display_compact", "Compact (one line)", lambda: self.controller.set_display_mode(self.selected_keys(), "compact")))
        disp.addAction(a("format.display_expanded", "Expanded (multi-line)", lambda: self.controller.set_display_mode(self.selected_keys(), "expanded")))
        m.addAction(a("format.clear", "Clear formats", lambda: self.set_style({k: None for k in (
            "font_family", "font_size", "bold", "italic", "underline", "color", "background", "h_align", "v_align",
            "wrap", "number_format", "border_top", "border_bottom", "border_left", "border_right")}, "Clear formats")))
        # Cell type
        m = mb.addMenu("&Cell")
        group = QActionGroup(self)
        for kind, aid in ((CellType.VALUE, "type.value"), (CellType.FORMULA, "type.formula"),
                          (CellType.SCRIPT, "type.script"), (CellType.LATEX, "type.latex")):
            act = a(aid, "Type: " + KIND_LABELS[kind], lambda k=kind: self.set_cell_type(k), checkable=True)
            group.addAction(act)
            m.addAction(act)
        m.addSeparator()
        m.addAction(a("type.parallel", "Parallel-safe formula", self.toggle_parallel, checkable=True))
        m.addSeparator()
        m.addAction(a("python.run_script", "Run script cell", self.run_script))
        # Python
        m = mb.addMenu("&Python")
        m.addAction(a("python.run", "&Run (initialise definitions)", self.run_all))
        m.addAction(a("python.calc_now", "Calculate &now", self.calculate_now))
        m.addAction(a("python.recalc_all", "Recalculate &all", self.recalculate_all))
        auto = a("python.auto", "Automatic recalculation", self.toggle_auto, checkable=True)
        m.addAction(auto)
        m.addSeparator()
        m.addAction(a("python.cancel", "&Cancel", self.cancel))
        m.addAction(a("python.restart", "Re&start Python session", self.restart_session))
        m.addSeparator()
        m.addAction(a("python.environment", "&Environment\u2026", self.environment_dialog))
        m.addAction(a("python.module_paths", "Module search &paths\u2026", self.module_paths_dialog))
        m.addSeparator()
        m.addAction(a("python.new_module", "New embedded module\u2026", self.new_module))
        m.addAction(a("python.code_window", "Open code in new window", lambda: self.open_code_window(self.code_dock.scope)))
        m.addAction(a("python.console", "Focus console input", self.focus_console))
        m.addAction(a("python.trust", "&Trust this workbook\u2026", self.trust_workbook))
        m.addAction(a("python.trusted_list", "Trusted &workbooks\u2026", self.trusted_workbooks_dialog))
        # Sheet
        m = mb.addMenu("&Sheet")
        m.addAction(a("sheet.new", "&New sheet", self.new_sheet))
        m.addAction(a("sheet.rename", "&Rename sheet\u2026", lambda: self.rename_sheet(self.tabs.currentIndex())))
        m.addAction(a("sheet.delete", "&Delete sheet", lambda: self.delete_sheet(self.tabs.currentIndex())))
        m.addAction(a("sheet.next", "Next sheet", lambda: self.tabs.setCurrentIndex(min(self.tabs.currentIndex() + 1, self.tabs.count() - 1))))
        m.addAction(a("sheet.prev", "Previous sheet", lambda: self.tabs.setCurrentIndex(max(self.tabs.currentIndex() - 1, 0))))
        # View
        m = mb.addMenu("&View")
        for dock, aid in ((self.console_dock, "view.console"), (self.code_dock, "view.code"), (self.details_dock, "view.details"),
                          (self.cell_editor, "view.cell_editor"), (self.undo_dock, "view.undo_history")):
            act = a(aid, dock.windowTitle(), lambda d=dock: (d.show(), d.raise_()))
            m.addAction(act)
        m.addSeparator()
        m.addAction(a("view.value", "View value in window", lambda: self.current_key() and self.open_value_viewer(self.current_key())))
        m.addAction(a("view.charts", "Charts panel", lambda: (self.charts_dock.show(), self.charts_dock.raise_())))
        zoom = m.addMenu("&Zoom")
        zoom.addAction(a("view.zoom_in", "Zoom in", lambda: self.view.set_zoom(self.view.zoom * 1.1)))
        zoom.addAction(a("view.zoom_out", "Zoom out", lambda: self.view.set_zoom(self.view.zoom / 1.1)))
        zoom.addAction(a("view.zoom_reset", "Actual size (100%)", lambda: self.view.set_zoom(1.0)))
        m.addAction(a("view.shortcuts", "Keyboard shortcuts\u2026", self.shortcuts_dialog))
        # Help
        m = mb.addMenu("&Help")
        m.addAction(a("help.selftest", "Run self-test", self.run_self_test))
        m.addAction(a("help.logs", "Open log folder", self.open_log_folder))
        m.addAction(a("help.about", "About PySheet", self.about))

        # Toolbars
        tb = QToolBar("Format")
        tb.setObjectName("toolbar_format")
        self.addToolBar(tb)
        self.font_box = QFontComboBox()
        self.font_box.setMaximumWidth(180)
        self.font_box.currentFontChanged.connect(lambda f: self._toolbar_style({"font_family": f.family()}))
        self.size_box = QSpinBox()
        self.size_box.setRange(6, 96)
        self.size_box.setValue(QFont().pointSize() if QFont().pointSize() > 0 else 10)
        self.size_box.valueChanged.connect(lambda v: self._toolbar_style({"font_size": v}))
        tb.addWidget(self.font_box)
        tb.addWidget(self.size_box)
        for aid, label in (("format.bold", "B"), ("format.italic", "I"), ("format.underline", "U")):
            act = self.actions[aid]
            act.setIconText(label)
            tb.addAction(act)
        tb.addSeparator()
        for aid, label in (("format.align_left", "\u2bc7"), ("format.align_center", "\u2261"), ("format.align_right", "\u2bc8")):
            self.actions[aid].setIconText(label)
            tb.addAction(self.actions[aid])
        tb.addAction(self.actions["format.text_color"])
        self.actions["format.text_color"].setIconText("A\u0332")
        tb.addAction(self.actions["format.fill"])
        self.actions["format.fill"].setIconText("Fill")
        tb.addAction(self.actions["format.merge"])
        self.actions["format.merge"].setIconText("Merge")
        tb.addSeparator()
        self.type_box = QComboBox()
        for kind in (CellType.VALUE, CellType.FORMULA, CellType.SCRIPT, CellType.LATEX):
            self.type_box.addItem(KIND_LABELS[kind], kind)
        self.type_box.setToolTip("Cell type")
        self.type_box.activated.connect(lambda i: self._guard(lambda: self.set_cell_type(CellType(self.type_box.itemData(i)))))
        tb.addWidget(self.type_box)

        tb2 = QToolBar("Python")
        tb2.setObjectName("toolbar_python")
        self.addToolBar(tb2)
        self.actions["python.run"].setIconText("\u25b6 Run")
        tb2.addAction(self.actions["python.run"])
        self.actions["python.calc_now"].setIconText("Calc")
        tb2.addAction(self.actions["python.calc_now"])
        self.actions["python.cancel"].setIconText("\u25a0 Cancel")
        tb2.addAction(self.actions["python.cancel"])

    def _apply_shortcuts(self) -> None:
        mapping = effective_shortcuts(self.settings.get("shortcuts") or {})
        for aid, action in self.actions.items():
            seq = mapping.get(aid)
            action.setShortcut(QKeySequence(seq) if seq else QKeySequence())
            action.setShortcutContext(Qt.WindowShortcut)

    # ------------------------------------------------------- attachment
    def _attach(self) -> None:
        ctl = self.controller
        if self._recovery_wb_id is not None and self._recovery_wb_id != ctl.wb.id:
            # the previous workbook was saved or deliberately discarded
            self.recovery.discard(self._recovery_wb_id)
        self._recovery_wb_id = ctl.wb.id
        self._bar_target = None
        ctl.wb.subscribe(self._on_wb_event)
        ctl.engine.subscribe(self._on_engine_event)
        ctl.latex_height = self._latex_height
        ctl.stack.subscribe(self._update_title)
        ctl.stack.subscribe(self._refresh_undo_panel)
        self._refresh_undo_panel()
        self._rebuild_tabs(select=ctl.wb.sheets[0].id)
        self.code_store.reset()
        self.code_dock.set_scope(("global", None))
        for dock in self.findChildren(CodeDock):
            if dock.pinned:
                dock.close()
        self.cell_editor.key = None
        self.cell_editor.hide()
        self.console.history.clear_history()
        self._update_trust_banner()
        self._update_title()
        self.actions["python.auto"].setChecked(ctl.engine.auto_recalc)
        self.runtime_label.setText("Python: not running (%s)" % ctl.engine.environment().label)

    def _rebuild_tabs(self, select: Optional[str] = None) -> None:
        wb = self.controller.wb
        target = select or self.current_sheet_id
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for sheet in wb.sheets:
            i = self.tabs.addTab(sheet.name)
            self.tabs.setTabData(i, sheet.id)
        ids = [s.id for s in wb.sheets]
        index = ids.index(target) if target in ids else 0
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        self._show_sheet(ids[index])

    def _show_sheet(self, sheet_id: str) -> None:
        if self.current_sheet_id == sheet_id and self.model is not None and self.model.wb is self.controller.wb:
            return
        old_sel = self.view.selectionModel()
        self.end_background_edit()
        self.current_sheet_id = sheet_id
        self.model = SheetModel(self.controller.wb, sheet_id, self.controller, self.view)
        self.model.set_zoom(self.view.zoom)
        self.view.setModel(self.model)
        if old_sel is not None:
            old_sel.deleteLater()
        self.view.selectionModel().currentChanged.connect(lambda *_: self._current_changed())
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_toolbar())
        self.view.apply_layout()
        self.view.backgrounds_changed()
        self.view.go_to(0, 0)
        self.view.setFocus()
        self.overlays.rebuild()
        self._current_changed()

    def _tab_changed(self, index: int) -> None:
        if index >= 0:
            self._show_sheet(self.tabs.tabData(index))

    def _tab_moved(self, frm: int, to: int) -> None:
        sid = self.tabs.tabData(to)
        try:
            self.controller.move_sheet(sid, to)
        except EditError as exc:
            QMessageBox.warning(self, "Move sheet", str(exc))

    # ---------------------------------------------------------- events
    def _notify(self) -> None:
        # Called from worker threads; coalesce wake-ups.
        if not self._wake_pending:
            self._wake_pending = True
            self.bridge.wake.emit()

    def _pump(self) -> None:
        self._wake_pending = False
        try:
            self.controller.engine.process_messages()
        except Exception as exc:  # pragma: no cover - defensive
            self.console.append("error", "engine error: %s\n" % exc)

    def _on_wb_event(self, event) -> None:
        if self.model is not None:
            self.model.on_model_event(event)
        self._charts_event(event)
        if isinstance(event, ev.LayoutChanged) and event.sheet_id == self.current_sheet_id:
            self.view.apply_layout()
        elif isinstance(event, ev.SheetsChanged):
            if event.kind == "removed" and event.sheet_id == self.current_sheet_id:
                self.current_sheet_id = None
                self.model = None
            self._rebuild_tabs(select=event.sheet_id if event.kind == "added" else None)
            self._refresh_code_docks()
            if self.cell_editor.key is not None and event.kind == "removed" and self.cell_editor.key[0] == event.sheet_id:
                self.cell_editor.key = None
                self.cell_editor.hide()
        elif isinstance(event, ev.CodeChanged):
            self.code_store.reload((event.scope, event.target))
            self._refresh_code_docks()
        elif isinstance(event, ev.SettingsChanged):
            if "auto_recalc" in event.keys:
                self.actions["python.auto"].setChecked(self.controller.engine.auto_recalc)
        if isinstance(event, ev.CellsChanged):
            self.cell_editor.cell_changed_externally(event.keys)
            if event.content and event.origin is None:
                self._maybe_auto_start(event.keys)
        if isinstance(event, (ev.CellsChanged, ev.ResultsChanged, ev.SpillChanged)):
            cur = self.current_key()
            if cur is not None:
                keys = getattr(event, "keys", None)
                if keys is None or cur in keys or isinstance(event, ev.SpillChanged):
                    self._refresh_formula_bar()
                    self._refresh_details()

    def _maybe_auto_start(self, keys) -> None:
        """A formula was entered while Python is not initialised.

        With no definitions code in the workbook there is nothing that "Run"
        would execute besides the formulas themselves, so start calculating
        right away; otherwise remind the user to press Run."""
        engine = self.controller.engine
        if not engine.trusted or engine.initialized or engine._initializing:
            return
        wb = self.controller.wb
        if not any(wb.cell(k) is not None and wb.cell(k).kind is CellType.FORMULA for k in keys):
            return
        has_code = bool(wb.global_code.strip() or any(s.code.strip() for s in wb.sheets)
                        or any(src.strip() for src in wb.modules.values()))
        if has_code:
            self.statusBar().showMessage("Formulas are not calculated yet \u2013 press Run (F5).", 8000)
        elif not getattr(self, "_auto_start_pending", False):
            self._auto_start_pending = True

            def start():
                self._auto_start_pending = False
                if not engine.initialized and not engine._initializing and self.controller.engine is engine:
                    self._guard(self.run_all)

            QTimer.singleShot(0, start)

    def _on_engine_event(self, event) -> None:
        if isinstance(event, HistoryEvent):
            self.console.history.update_record(event.record)
        elif isinstance(event, ConsoleEvent):
            self.console.append(event.stream, event.text, event.source)
            if event.stream in ("error", "stderr") and not self.console_dock.isVisible():
                self.console_dock.show()
        elif isinstance(event, StatusEvent):
            self.progress.setVisible(event.busy)
            self.cancel_btn.setVisible(event.busy)
            text = event.message if event.busy else ("%d cell%s waiting" % (event.pending, "" if event.pending == 1 else "s") if event.pending else "Ready")
            self.status_label.setText(text)
        elif isinstance(event, ProgressEvent):
            if event.fraction is not None:
                self.progress.setRange(0, 1000)
                self.progress.setValue(int(event.fraction * 1000))
            else:
                self.progress.setRange(0, 0)
            if event.message:
                self.status_label.setText(event.message)
        elif isinstance(event, RuntimeEvent):
            if event.state == "ready" and event.info:
                env = self.controller.engine.env
                self.runtime_label.setText("Python %s \u2013 %s" % (event.info.get("python"), env.label if env else ""))
            elif event.state in ("stopped", "crashed"):
                self.runtime_label.setText("Python: not running")
                self.progress.setRange(0, 0)
            else:
                self.runtime_label.setText(event.message)
        elif isinstance(event, CancelUnresponsiveEvent):
            answer = QMessageBox.question(
                self, "Python is not responding",
                "The running code did not stop within %.0f seconds (it may be inside a native library).\n\n"
                "Restart the Python session? Variables and objects in memory will be lost; cached cell values "
                "are kept." % event.seconds)
            if answer == QMessageBox.Yes:
                self.controller.engine.restart_runtime()
        elif isinstance(event, (ScriptDoneEvent, RunDoneEvent)):
            self.progress.setRange(0, 0)

    def _update_title(self) -> None:
        saving = " (saving\u2026)" if getattr(self, "_saving_title", False) else ""
        self.setWindowTitle("%s%s \u2013 PySheet" % (self.controller.title, saving))
        stack = self.controller.stack
        if "edit.undo" in self.actions:
            self.actions["edit.undo"].setEnabled(stack.can_undo())
            self.actions["edit.undo"].setText("&Undo %s" % stack.undo_label() if stack.can_undo() else "&Undo")
            self.actions["edit.redo"].setEnabled(stack.can_redo())
            self.actions["edit.redo"].setText("&Redo %s" % stack.redo_label() if stack.can_redo() else "&Redo")

    def _update_trust_banner(self) -> None:
        ctl = self.controller
        untrusted = not ctl.engine.trusted
        self.trust_banner.setVisible(untrusted)
        if untrusted:
            self.trust_label.setText(
                "\u26a0 This workbook contains Python code that has not been trusted on this computer. "
                "Code is disabled; cached results are shown. Only trust workbooks from sources you trust \u2013 "
                "trusted code runs with your user permissions.")

    # ----------------------------------------------------------- helpers
    def current_key(self):
        idx = self.view.currentIndex()
        if not idx.isValid() or self.current_sheet_id is None:
            return None
        return (self.current_sheet_id, idx.row(), idx.column())

    def selected_keys(self, limit: int = 1_000_000):
        keys = []
        for (r1, c1, r2, c2) in self.view.selected_regions():
            if (r2 - r1 + 1) * (c2 - c1 + 1) > limit:
                raise EditError("selection too large for this operation")
            keys.extend((self.current_sheet_id, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1))
        return list(dict.fromkeys(keys))

    def _text_focus(self):
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QPlainTextEdit)) and not w.isReadOnly():
            return w
        return None

    def _current_changed(self) -> None:
        # The formula bar follows immediately; heavier panels wait until the
        # cursor rests, so holding an arrow key stays smooth.
        self._refresh_formula_bar()
        if getattr(self, "_panel_timer", None) is None:
            self._panel_timer = QTimer(self)
            self._panel_timer.setSingleShot(True)
            self._panel_timer.setInterval(60)
            self._panel_timer.timeout.connect(self._refresh_panels)
        self._panel_timer.start()

    def _refresh_panels(self) -> None:
        key = self.current_key()
        if key is not None:
            self.cell_editor.selection_changed(key)
        self._refresh_details()
        self._update_toolbar()

    def _refresh_formula_bar(self) -> None:
        key = self.current_key()
        if key is None or self._bar_target is not None:
            return  # an edit in the formula bar is in progress
        content = self.controller.wb.content(key)
        cell = self.controller.wb.cell(key)
        label = KIND_LABELS[content.kind] if cell is not None and not cell.is_blank else ""
        if cell is not None and cell.flags and cell.flags.get("parallel"):
            label += " \u2225"
        if is_image_cell(cell) and cell.kind is CellType.VALUE:
            label = "Picture"
        self.formula_bar.show_cell(format_cell(key[1], key[2]), label, edit_text(content))

    def _refresh_details(self) -> None:
        key = self.current_key()
        if key is not None and self.details_dock.isVisible():
            self.details.show_cell(self.controller.wb, self.controller.engine, key)

    def _update_toolbar(self) -> None:
        key = self.current_key()
        if key is None:
            return
        self._updating_toolbar = True
        try:
            style = self.controller.wb.style_of(key)
            self.actions["format.bold"].setChecked(bool(style.bold))
            self.actions["format.italic"].setChecked(bool(style.italic))
            self.actions["format.underline"].setChecked(bool(style.underline))
            cell = self.controller.wb.cell(key)
            kind = cell.kind if cell is not None else CellType.VALUE
            self.type_box.setCurrentIndex(self.type_box.findData(kind))
            for k, aid in ((CellType.VALUE, "type.value"), (CellType.FORMULA, "type.formula"),
                           (CellType.SCRIPT, "type.script"), (CellType.LATEX, "type.latex")):
                self.actions[aid].setChecked(k is kind)
            self.actions["type.parallel"].setChecked(bool(cell is not None and cell.flags and cell.flags.get("parallel")))
            self.font_box.blockSignals(True)
            self.size_box.blockSignals(True)
            if style.font_family:
                self.font_box.setCurrentFont(QFont(style.font_family))
            if style.font_size:
                self.size_box.setValue(int(style.font_size))
            self.font_box.blockSignals(False)
            self.size_box.blockSignals(False)
        finally:
            self._updating_toolbar = False

    # ------------------------------------------------------------- editing
    def _commit_formula_bar(self, text: str, move: bool = True) -> None:
        self.view.clear_references(self.formula_bar.editor)
        key = self._bar_target or self.current_key()
        self._bar_target = None
        if key is None or not self._sheet_exists(key[0]):
            return
        try:
            self.controller.edit_cell(key, text)
        except EditError as exc:
            QMessageBox.warning(self, "PySheet", str(exc))
        if move:
            self.select_cell(key)
            self.view.move_cursor("down")
        else:
            self._refresh_formula_bar()

    def _commit_formula_bar_fill(self, text: str) -> None:
        self.view.clear_references(self.formula_bar.editor)
        try:
            self.fill_selection(text)
        except EditError as exc:
            QMessageBox.warning(self, "PySheet", str(exc))
        self._bar_target = None
        self._refresh_formula_bar()
        self.view.setFocus()

    def _bar_text_changed(self) -> None:
        bar = self.formula_bar.editor
        if bar.hasFocus() or self._bar_target is not None:
            target = self._bar_target or self.current_key()
            name = None
            if target is not None and self._sheet_exists(target[0]):
                name = self.controller.wb.sheet(target[0]).name
            self.view.show_references(bar, name)

    def _cancel_formula_bar(self) -> None:
        self.view.clear_references(self.formula_bar.editor)
        self._bar_target = None
        self._refresh_formula_bar()
        self.view.setFocus()

    # ---------------------------------------------------- point mode
    def _focus_changed(self, old, new) -> None:
        import time

        bar = self.formula_bar.editor
        if new is bar and self._bar_target is None:
            self._bar_target = self.current_key()
            self._bar_text_changed()
        elif old is bar and new is self.view and self._bar_target is not None:
            QTimer.singleShot(0, self._bar_left)
        dock = getattr(self, "cell_editor", None)
        if dock is not None and old is dock.pane.editor and new is self.view:
            self._dock_left = time.monotonic()

    def _bar_left(self) -> None:
        """Focus went from the formula bar to the grid: either the click is
        inserting a reference (keep editing) or it ends the edit (commit)."""
        bar = self.formula_bar.editor
        if self._bar_target is None or bar.hasFocus() or self.view._pointing is not None:
            return
        self._commit_formula_bar(bar.toPlainText(), move=False)

    def _reference_target(self):
        import time

        bar = self.formula_bar.editor
        if self._bar_target is not None and self._sheet_exists(self._bar_target[0]):
            return (bar, self._bar_target[0])
        dock = self.cell_editor
        if dock.isVisible() and dock.key is not None and time.monotonic() - self._dock_left < 0.5 \
                and dock._combo_kind() in (CellType.FORMULA, CellType.SCRIPT):
            dock.pane.editor.point_always = True
            return (dock.pane.editor, dock.key[0])
        return None

    def edit_current(self) -> None:
        idx = self.view.currentIndex()
        if idx.isValid():
            self.view.edit(idx)

    def undo(self) -> None:
        w = self._text_focus()
        if w is not None:
            w.undo()
            return
        self.controller.stack.undo()

    def redo(self) -> None:
        w = self._text_focus()
        if w is not None:
            w.redo()
            return
        self.controller.stack.redo()

    def copy(self) -> None:
        w = self._text_focus()
        if w is not None:
            w.copy()
            return
        region = self.view.bounding_region()
        if region is None:
            return
        text, grid = self.controller.copy_block(self.current_sheet_id, region)
        r1, c1, r2, c2 = region
        source = [[(self.current_sheet_id, r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        QApplication.clipboard().setText(text)
        self._clip = (text, grid, source)

    def cut(self) -> None:
        """Cut marks the cells; pasting moves them (references follow)."""
        w = self._text_focus()
        if w is not None:
            w.cut()
            return
        region = self.view.bounding_region()
        if region is None:
            return
        self.copy()
        self._cut = (self.current_sheet_id, region, self._clip[0] if self._clip else None)
        self.view.cut_region = (self.current_sheet_id, region)
        self.view.viewport().update()

    def _clear_cut(self) -> None:
        self._cut = None
        if getattr(self.view, "cut_region", None) is not None:
            self.view.cut_region = None
            self.view.viewport().update()

    def paste(self, values_only: bool = False) -> None:
        w = self._text_focus()
        if w is not None:
            w.paste()
            return
        key = self.current_key()
        if key is None:
            return
        text = QApplication.clipboard().text()
        mime = QApplication.clipboard().mimeData()
        if not text and mime is not None and mime.hasImage():
            image = QApplication.clipboard().image()
            if not image.isNull():
                self.insert_picture(bool(self.settings.get("paste_images_floating")), image)
                return
        if self._cut is not None and self._cut[2] == text and not values_only:
            src_sheet, region, _ = self._cut
            self._clear_cut()
            if self._sheet_exists(src_sheet):
                self._move_block(src_sheet, region, key[0], key[1], key[2])
                return
        if self._clip is not None and self._clip[0] == text:
            if values_only:
                self.controller.paste_values(key, self._clip[2])
            else:
                src = self._clip[2][0][0] if self._clip[2] and self._clip[2][0] else None
                offset = (key[1] - src[1], key[2] - src[2]) if src is not None else None
                if offset is not None and offset != (0, 0):
                    contents = [c for row in self._clip[1] for c, _ in row]
                    adjust = self._ask_adjust(contents)
                    if adjust is None:
                        return
                    if not adjust:
                        offset = None
                self.controller.paste_block(key, self._clip[1], offset=offset)
        elif text:
            self.controller.paste_text(key, text)

    # ------------------------------------------------ structural editing
    def _ask_adjust(self, contents) -> Optional[bool]:
        """Should copied formulas get their relative references adjusted?
        None = cancel.  Follows the preference; asks only when it matters."""
        if not self.controller.has_relative_refs(contents):
            return True
        mode = self.settings.get("adjust_references_on_copy") or "ask"
        if mode == "always":
            return True
        if mode == "never":
            return False
        from PySide6.QtWidgets import QCheckBox

        box = QMessageBox(QMessageBox.Question, "Copy formulas",
                          'The copied formulas contain cell references such as cell("A1").\n\n'
                          "Adjust them to the new position (as a spreadsheet does), or keep them pointing "
                          "at the same cells?\n\nTip: parts marked with $ (cell(\"$A$1\")) never change.",
                          QMessageBox.NoButton, self)
        adjust_btn = box.addButton("Adjust references", QMessageBox.YesRole)
        keep_btn = box.addButton("Keep as is", QMessageBox.NoRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(adjust_btn)
        remember = QCheckBox("Do not ask again (change in Preferences)")
        box.setCheckBox(remember)
        self._exec_dialog(box)
        clicked = box.clickedButton()
        if clicked not in (adjust_btn, keep_btn):
            return None
        result = clicked is adjust_btn
        if remember.isChecked():
            self.settings.set("adjust_references_on_copy", "always" if result else "never")
        return result

    def fill_cells(self, source, target) -> None:
        """Fill handle: copy *source* over *target*."""
        sid = self.current_sheet_id
        r1, c1, r2, c2 = source
        contents = [self.controller.wb.content((sid, r, c)) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
        adjust = self._ask_adjust(contents)
        if adjust is None:
            return
        self.controller.fill(sid, source, target, adjust=adjust)

    def fill_selection(self, text: str) -> None:
        """Ctrl+Enter: the typed entry goes into every selected cell."""
        anchor = self._bar_target or self.current_key()
        if anchor is None:
            return
        keys = self.selected_keys() or [anchor]
        if anchor not in keys:
            keys = [anchor]
        adjust = True
        if len(keys) > 1:
            from pysheet.core.parsing import parse_input

            adjust = self._ask_adjust([parse_input(text)])
            if adjust is None:
                return
        self.controller.fill_selection(anchor, keys, text, adjust=adjust)
        self._refresh_formula_bar()

    def _move_block(self, src_sheet: str, region, dst_sheet: str, row: int, col: int) -> None:
        r1, c1, r2, c2 = region
        dest = (row, col, row + r2 - r1, col + c2 - c1)
        if self.controller.destination_occupied(dst_sheet, dest, exclude=region, exclude_sheet=src_sheet):
            answer = QMessageBox.question(self, "Move cells", "There is already data in the destination. Replace it?")
            if answer != QMessageBox.Yes:
                return
        self.controller.move_cells(src_sheet, region, dst_sheet, row, col)
        if dst_sheet == self.current_sheet_id:
            self.view.select_region(dest, (row, col))

    def drag_cells(self, source, row: int, col: int, copy: bool = False) -> None:
        sid = self.current_sheet_id
        if not copy:
            self._move_block(sid, source, sid, row, col)
            return
        _, grid = self.controller.copy_block(sid, source)
        contents = [c for line in grid for c, _ in line]
        adjust = self._ask_adjust(contents)
        if adjust is None:
            return
        self.controller.paste_block((sid, row, col), grid,
                                    offset=(row - source[0], col - source[1]) if adjust else None)

    def _line_selection(self, axis: Optional[str]):
        """(axis, first index, count) for the selection; whole rows/columns
        decide the axis when *axis* is None (rows otherwise)."""
        region = self.view.bounding_region()
        if region is None:
            key = self.current_key()
            if key is None:
                return None
            region = (key[1], key[2], key[1], key[2])
        if axis is None:
            sm = self.view.selectionModel()
            full_cols = [c for c in range(region[1], region[3] + 1) if sm.isColumnSelected(c, QModelIndex())]
            full_rows = [r for r in range(region[0], region[2] + 1) if sm.isRowSelected(r, QModelIndex())]
            axis = "col" if full_cols and not full_rows else "row"
        if axis == "row":
            return "row", region[0], region[2] - region[0] + 1
        return "col", region[1], region[3] - region[1] + 1

    def insert_lines(self, axis: Optional[str], before: bool = True) -> None:
        sel = self._line_selection(axis)
        if sel is None:
            return
        axis, first, count = sel
        at = first if before else first + count
        self._clear_cut()
        self.controller.insert_lines(self.current_sheet_id, axis, at, count)

    def delete_lines(self, axis: Optional[str]) -> None:
        sel = self._line_selection(axis)
        if sel is None:
            return
        axis, first, count = sel
        self._clear_cut()
        n = self.controller.delete_lines(self.current_sheet_id, axis, first, count)
        if n:
            self.statusBar().showMessage("%d cell reference%s adjusted" % (n, "" if n == 1 else "s"), 5000)

    def reset_sizes(self, axis: str, indices=None) -> None:
        if indices is None:
            region = self.view.bounding_region()
            if region is None:
                key = self.current_key()
                if key is None:
                    return
                region = (key[1], key[2], key[1], key[2])
            indices = range(region[0], region[2] + 1) if axis == "row" else range(region[1], region[3] + 1)
        self.controller.reset_sizes(self.current_sheet_id, axis, list(indices))

    def _header_menu(self, axis: str, pos) -> None:
        header = self.view.horizontalHeader() if axis == "col" else self.view.verticalHeader()
        index = header.logicalIndexAt(pos)
        if index < 0:
            return
        sm = self.view.selectionModel()
        selected = (sm.isColumnSelected(index, QModelIndex()) if axis == "col"
                    else sm.isRowSelected(index, QModelIndex()))
        if not selected:
            # select just this row/column (selectRow() would extend the
            # selection if a modifier key happens to be held)
            from PySide6.QtCore import QItemSelectionModel

            idx = self.view.model().index(index if axis == "row" else 0, index if axis == "col" else 0)
            flags = QItemSelectionModel.ClearAndSelect | (QItemSelectionModel.Columns if axis == "col"
                                                          else QItemSelectionModel.Rows)
            sm.setCurrentIndex(idx, flags)
        word = "column" if axis == "col" else "row"
        sel = self._line_selection(axis)
        n = sel[2] if sel else 1
        plural = "s" if n > 1 else ""
        menu = QMenu(self)
        if axis == "row":
            menu.addAction("Insert %d row%s above" % (n, plural), lambda: self._guard(lambda: self.insert_lines("row")))
            menu.addAction("Insert %d row%s below" % (n, plural), lambda: self._guard(lambda: self.insert_lines("row", before=False)))
        else:
            menu.addAction("Insert %d column%s left" % (n, plural), lambda: self._guard(lambda: self.insert_lines("col")))
            menu.addAction("Insert %d column%s right" % (n, plural), lambda: self._guard(lambda: self.insert_lines("col", before=False)))
        menu.addAction("Delete %s%s" % (word, plural), lambda: self._guard(lambda: self.delete_lines(axis)))
        menu.addSeparator()
        menu.addAction("Reset %s" % ("width" if axis == "col" else "height"), lambda: self.reset_sizes(axis))
        menu.addSeparator()
        for aid in ("edit.cut", "edit.copy", "edit.paste", "edit.clear"):
            menu.addAction(self.actions[aid])
        self._exec_menu(menu, header.mapToGlobal(pos))

    def select_all(self) -> None:
        w = self._text_focus()
        if w is not None:
            w.selectAll()
            return
        self.view.selectAll()

    def clear_selection(self, formats: bool = False) -> None:
        w = self._text_focus()
        if w is not None and not formats:
            cursor = w.textCursor()
            if cursor.hasSelection():
                cursor.removeSelectedText()
            else:
                cursor.deleteChar()
            w.setTextCursor(cursor)
            return
        self.controller.clear(self.selected_keys(), formats=formats)

    def set_style(self, props: dict, label: str = "Format cells") -> None:
        self.controller.apply_style(self.selected_keys(), props, label)
        self._update_toolbar()

    def _toolbar_style(self, props: dict) -> None:
        if not self._updating_toolbar:
            self._guard(lambda: self.set_style(props))

    def _code_focus(self) -> Optional[CodePane]:
        """The code pane containing the focus widget, if any."""
        w = QApplication.focusWidget()
        while w is not None:
            if isinstance(w, CodePane):
                return w
            w = w.parentWidget()
        return None

    def toggle_style(self, prop: str) -> None:
        if isinstance(QApplication.focusWidget(), CodeEditor):
            return
        key = self.current_key()
        if key is None:
            return
        current = getattr(self.controller.wb.style_of(key), prop)
        self.set_style({prop: None if current else True})

    def pick_color(self, prop: str) -> None:
        key = self.current_key()
        initial = getattr(self.controller.wb.style_of(key), prop) if key else None
        color = QColorDialog.getColor(QColor(initial or ("#000000" if prop == "color" else "#ffffff")), self)
        if color.isValid():
            self.set_style({prop: color.name()})

    def borders(self, mode: str) -> None:
        region = self.view.bounding_region()
        if region is not None:
            self.controller.apply_borders(self.current_sheet_id, region, mode)

    def number_format(self) -> None:
        labels = [p[0] for p in PRESETS] + ["Custom\u2026"]
        choice, ok = QInputDialog.getItem(self, "Number format", "Format:", labels, 0, False)
        if not ok:
            return
        if choice == "Custom\u2026":
            spec, ok = QInputDialog.getText(
                self, "Custom number format",
                "Python format spec for numbers (e.g. .4f, ,.2f, .2%, .3e)\nor strftime pattern for dates (e.g. %d.%m.%Y):")
            if not ok:
                return
            spec = spec.strip() or None
        else:
            spec = dict(PRESETS)[choice]
        self.set_style({"number_format": spec}, "Number format")

    def merge(self) -> None:
        region = self.view.bounding_region()
        if region is None:
            return
        r1, c1, r2, c2 = region
        sheet = self.controller.wb.sheet(self.current_sheet_id)
        hidden = [k for k, cell in sheet.cells.items() if r1 <= k[0] <= r2 and c1 <= k[1] <= c2 and k != (r1, c1) and not cell.is_blank]
        if hidden and QMessageBox.question(self, "Merge cells", "Merging keeps only the upper-left value. Continue?") != QMessageBox.Yes:
            return
        self.controller.merge(self.current_sheet_id, region)

    def unmerge(self) -> None:
        region = self.view.bounding_region()
        if region is not None:
            self.controller.unmerge(self.current_sheet_id, region)

    def set_cell_type(self, kind: CellType) -> None:
        self.controller.set_cell_type(self.selected_keys(), kind)
        self._current_changed()

    def toggle_parallel(self) -> None:
        self.controller.toggle_parallel(self.selected_keys())
        self._current_changed()

    def _on_resize_committed(self, axis: str, sizes: dict) -> None:
        if self.current_sheet_id is not None:
            self._guard(lambda: self.controller.resize(self.current_sheet_id, axis, sizes))

    # ---------------------------------------------------------- navigation
    def go_to_reference(self, text: str) -> None:
        try:
            ref = parse_ref(text.strip())
        except AddressError as exc:
            QMessageBox.warning(self, "Go to", str(exc))
            return
        if ref.sheet is not None:
            try:
                sid = self.controller.wb.sheet(ref.sheet).id
            except KeyError:
                QMessageBox.warning(self, "Go to", "No sheet named %r" % ref.sheet)
                return
            self.tabs.setCurrentIndex([s.id for s in self.controller.wb.sheets].index(sid))
        self.view.select_region((ref.r1, ref.c1, ref.r2, ref.c2))
        self.view.setFocus()

    def goto_dialog(self) -> None:
        pane = self._code_focus()
        if pane is not None:
            pane.editor.ask_go_to_line()
            return
        text, ok = QInputDialog.getText(self, "Go to", "Reference (e.g. B12, Sheet2!A1:C5):")
        if ok and text.strip():
            self.go_to_reference(text)

    def show_find(self) -> None:
        pane = self._code_focus()
        if pane is not None:
            pane.find_bar.open(False)
            return
        if self.find_dialog is None:
            self.find_dialog = FindDialog(self)
            self.find_dialog.find_next.connect(self._find_next)
        self.find_dialog.show()
        self.find_dialog.raise_()
        self.find_dialog.text.setFocus()

    def _find_next(self, text: str, match_case: bool, formulas: bool) -> None:
        if not text:
            return
        needle = text if match_case else text.lower()
        sheet = self.controller.wb.sheet(self.current_sheet_id)
        cur = self.current_key()
        start = (cur[1], cur[2]) if cur else (-1, -1)
        candidates = sorted(set(sheet.cells) | set(sheet.spill_owner))

        def matches(rc):
            cell = sheet.cells.get(rc)
            hay = []
            if cell is not None:
                if formulas and cell.source:
                    hay.append(cell.source)
                if cell.kind is CellType.VALUE or cell.kind is CellType.FORMULA:
                    hay.append(self.model.display_text(cell, rc[0], rc[1], self.controller.wb.styles.get(cell.style_id)))
            elif rc in sheet.spill_owner:
                hay.append(str(sheet.spill_values.get(rc)))
            return any(needle in (h if match_case else h.lower()) for h in hay)

        ordered = [rc for rc in candidates if rc > start] + [rc for rc in candidates if rc <= start]
        for rc in ordered:
            if matches(rc):
                self.view.go_to(*rc)
                self.find_dialog.status.setText("Found at %s" % format_cell(*rc))
                return
        self.find_dialog.status.setText("Not found")

    # ------------------------------------------------------------ sheets
    def new_sheet(self) -> None:
        sid = self.controller.add_sheet(index=self.tabs.currentIndex() + 1)
        self._rebuild_tabs(select=sid)

    def rename_sheet(self, index: int) -> None:
        if index < 0:
            return
        sid = self.tabs.tabData(index)
        name, ok = QInputDialog.getText(self, "Rename sheet", "Sheet name:", text=self.controller.wb.sheet(sid).name)
        if ok:
            try:
                self.controller.rename_sheet(sid, name)
            except EditError as exc:
                QMessageBox.warning(self, "Rename sheet", str(exc))

    def delete_sheet(self, index: int) -> None:
        if index < 0:
            return
        sid = self.tabs.tabData(index)
        name = self.controller.wb.sheet(sid).name
        if QMessageBox.question(self, "Delete sheet", "Delete sheet %r? (This can be undone.)" % name) == QMessageBox.Yes:
            try:
                self.controller.remove_sheet(sid)
            except EditError as exc:
                QMessageBox.warning(self, "Delete sheet", str(exc))

    def _tab_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        menu = QMenu(self)
        menu.addAction("Insert sheet", self.new_sheet)
        if index >= 0:
            menu.addAction("Rename\u2026", lambda: self.rename_sheet(index))
            menu.addAction("Delete", lambda: self.delete_sheet(index))
            menu.addAction("Edit sheet code", lambda: self.show_code(("sheet", self.tabs.tabData(index))))
        menu.exec(self.tabs.mapToGlobal(pos))

    def _grid_menu(self, pos) -> None:
        menu = QMenu(self)
        key = self.current_key()
        if key is not None:
            menu.addAction("Open in cell editor", lambda: self.open_cell_editor(key))
            self._add_comment_actions(menu, key)
            menu.addAction(self.actions["format.conditional"])
            menu.addSeparator()
        if key is not None and is_image_cell(self.controller.wb.cell(key)) and self.controller.wb.cell(key).kind is CellType.VALUE:
            menu.addAction("Float picture over the sheet", lambda: self._guard(lambda: self.controller.float_picture(key)))
            menu.addAction("Send picture behind the cells", lambda: self._guard(lambda: self.send_picture_behind(key)))
            menu.addSeparator()
        bg = self.view.background_at(pos)
        if bg is not None:
            pic = self.view.backgrounds()[bg]
            self._background_actions(menu.addMenu("Picture behind the cells: %s" % pic.label()), bg)
            menu.addSeparator()
        if key is not None and control_of(self.controller.wb.cell(key)) is not None:
            menu.addAction(self.actions["insert.properties"])
            menu.addAction(self.actions["insert.remove"])
            menu.addSeparator()
        else:
            sub = menu.addMenu("Insert control")
            for t in ("button", "checkbox", "dropdown", "slider"):
                sub.addAction(self.actions["insert." + t])
            menu.addSeparator()
        for aid in ("edit.cut", "edit.copy", "edit.paste", "edit.paste_values", None, "edit.clear", "edit.clear_all", None,
                    "edit.insert_rows", "edit.insert_cols", "edit.delete_rows", "edit.delete_cols", None,
                    "type.value", "type.formula", "type.script", "type.latex", "type.parallel", None,
                    "python.run_script", None, "format.merge", "format.unmerge", "format.number"):
            if aid is None:
                menu.addSeparator()
            else:
                menu.addAction(self.actions[aid])
        self._exec_menu(menu, self.view.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ python
    def _ask_trust(self) -> bool:
        answer = QMessageBox.question(
            self, "Trust workbook",
            "Python execution is disabled for this workbook because it has not been trusted.\n\n"
            "Trusted workbooks run arbitrary Python code with your user permissions (this is not a sandbox). "
            "Trust it only if you trust its source.\n\nTrust this workbook and enable Python?")
        if answer == QMessageBox.Yes:
            self.trust_workbook(confirmed=True)
            return True
        return False

    def trust_workbook(self, confirmed: bool = False) -> None:
        if self.controller.engine.trusted:
            QMessageBox.information(self, "Trust", "This workbook is already trusted.")
            return
        if not confirmed and not self._ask_trust():
            return
        if confirmed:
            self.controller.trust()
            self._update_trust_banner()

    def run_all(self) -> None:
        self.code_store.commit_all()
        self.controller.engine.initialize()

    def run_definitions(self, scope: str, target: Optional[str]) -> None:
        self._guard(lambda: self.controller.engine.run_definitions(scope, target))

    def run_script(self, key=None) -> None:
        key = key or self.current_key()
        if key is None:
            return
        cell = self.controller.wb.cell(key)
        if cell is None or cell.kind is not CellType.SCRIPT:
            QMessageBox.information(self, "Run script", "The current cell is not a Script cell.\n"
                                    "Use Cell \u25b8 Type: Script to create one.")
            return
        engine = self.controller.engine
        if not engine.initialized and not engine._initializing:
            if QMessageBox.question(self, "Run script", "Python definitions have not been run in this session.\n\n"
                                    "Run them now (Python \u25b8 Run) and then the script?") != QMessageBox.Yes:
                return
            self.run_all()
        try:
            engine.run_script(key)
        except NotInitializedError as exc:
            QMessageBox.information(self, "Run script", str(exc))

    def calculate_now(self) -> None:
        engine = self.controller.engine
        if not engine.initialized:
            self.run_all()
        else:
            engine.calculate_now()

    def recalculate_all(self) -> None:
        engine = self.controller.engine
        if not engine.initialized:
            self.run_all()
        else:
            engine.recalculate_all()

    def toggle_auto(self) -> None:
        self.controller.set_setting("auto_recalc", not self.controller.engine.auto_recalc)

    def cancel(self) -> None:
        self.controller.engine.cancel()

    def restart_session(self) -> None:
        if QMessageBox.question(self, "Restart Python", "Restart the Python session? Variables and objects in memory "
                                "are lost; cell values are kept.") == QMessageBox.Yes:
            self.controller.engine.restart_runtime()

    def environment_dialog(self) -> None:
        dlg = EnvironmentDialog(self.settings.get("python_executable"), self.controller.wb.settings.get("python_executable"), self)
        if dlg.exec() != EnvironmentDialog.Accepted:
            return
        global_path, wb_path = dlg.values()
        self.settings.set("python_executable", global_path)
        self.controller.engine.global_python = global_path
        self.controller.set_setting("python_executable", wb_path)
        env = self.controller.engine.environment()
        if self.controller.engine.runtime_running:
            # The old session belongs to the old interpreter: restart and re-run.
            self.controller.engine.restart_runtime()
            self.run_all()
        self.runtime_label.setText("Python: %s" % env.label)
        self.statusBar().showMessage("Workbook code now runs in %s" % env.label, 6000)

    def shortcuts_dialog(self) -> None:
        dlg = ShortcutsDialog(self.settings.get("shortcuts") or {}, self)
        if dlg.exec() == ShortcutsDialog.Accepted:
            self.settings.set("shortcuts", dlg.overrides())
            self._apply_shortcuts()

    # ------------------------------------------------------------ pictures
    def _image_value(self, source):
        """ImageValue from a file path or a QImage (PNG; SVG files stay vector)."""
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage

        from pyshared.kernel.plotting import _svg_size
        from pyshared.kernel.values import ImageValue

        if isinstance(source, str) and source.lower().endswith(".svg"):
            with open(source, "rb") as fh:
                data = fh.read()
            w, h = _svg_size(data[:4000].decode("utf-8", "replace"))
            return ImageValue(data, "svg", w, h, 1.0, os.path.basename(source))
        image = QImage(source) if isinstance(source, str) else source
        if image.isNull():
            raise EditError("the file is not a picture PySheet can read (PNG, JPG, BMP, GIF, SVG)")
        if max(image.width(), image.height()) > 4000:
            image = image.scaled(4000, 4000, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        image.save(buf, "PNG")
        name = os.path.basename(source) if isinstance(source, str) else "clipboard"
        return ImageValue(bytes(buf.data()), "png", image.width(), image.height(), 1.0, name)

    def insert_picture(self, floating: bool, source=None) -> None:
        key = self.current_key()
        if key is None:
            return
        if source is None:
            source, _ = QFileDialog.getOpenFileName(self, "Insert picture", os.path.dirname(self.controller.path or ""),
                                                    "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.svg);;All files (*)")
            if not source:
                return
        cell = self.controller.wb.cell(key)
        if cell is not None and not cell.is_blank:
            if QMessageBox.question(self, "Insert picture", "%s is not empty. Replace its content with the picture?"
                                    % format_cell(key[1], key[2])) != QMessageBox.Yes:
                return
        self.controller.insert_picture(key, self._image_value(source), floating)

    # ---------------------------------------------- pictures behind the cells
    def insert_background_picture(self, source=None) -> Optional[int]:
        """Insert → Picture behind the cells: top-left corner at the current cell."""
        key = self.current_key()
        if key is None:
            return None
        if source is None:
            source, _ = QFileDialog.getOpenFileName(self, "Picture behind the cells", os.path.dirname(self.controller.path or ""),
                                                    "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.svg);;All files (*)")
            if not source:
                return None
        image = self._image_value(source)
        index = self.controller.insert_background(key[0], key[1], key[2], image,
                                                  os.path.basename(source) if isinstance(source, str) else "")
        self.statusBar().showMessage("The picture is behind the cells: right-click it to move, resize or fade it.", 8000)
        return index

    def send_picture_behind(self, key) -> None:
        self.overlays.select(None)
        self.controller.send_picture_behind_cells(key)
        self.statusBar().showMessage("The picture is behind the cells: right-click it to move, resize or fade it.", 8000)

    def _background_actions(self, menu: QMenu, index: int) -> None:
        sid = self.current_sheet_id
        pic = self.controller.wb.sheet(sid).backgrounds[index]
        ctl = self.controller
        menu.addAction("Move or resize", lambda: self.edit_background(index))
        opacity = menu.addMenu("Opacity")
        for value in (1.0, 0.75, 0.5, 0.25):
            act = opacity.addAction("%d %%" % round(value * 100), lambda v=value: self._guard(
                lambda: ctl.update_background(sid, index, "Background picture opacity", opacity=v)))
            act.setCheckable(True)
            act.setChecked(abs(pic.opacity - value) < 1e-6)

        def original_size():
            from pysheet.core.backgrounds import MAX_SIZE, natural_size

            w, h = natural_size(pic.image)
            scale = min(1.0, MAX_SIZE / w, MAX_SIZE / h)
            ctl.update_background(sid, index, "Background picture size", width=max(8, int(w * scale)),
                                  height=max(8, int(h * scale)))

        menu.addAction("Original size", lambda: self._guard(original_size))
        menu.addAction("Bring in front of the cells", lambda: self._guard(lambda: self.select_cell(
            ctl.bring_background_to_front(sid, index))))
        menu.addSeparator()
        menu.addAction("Copy image", lambda: QApplication.clipboard().setImage(_qimage(pic.image)))
        menu.addAction("Save image\u2026", lambda: save_chart_png(self, pic.image))
        menu.addSeparator()
        menu.addAction("Delete picture", lambda: self.delete_background(index))

    def background_menu(self, index: int, global_pos) -> None:
        menu = QMenu(self)
        self._background_actions(menu, index)
        self._exec_menu(menu, global_pos)

    def edit_background(self, index: int):
        """Show the move / resize frame over background picture *index*."""
        from .backgrounds import HINT, BackgroundEditFrame

        self.end_background_edit()
        self.background_editor = BackgroundEditFrame(self, index)
        self.view.viewport().update()
        self.statusBar().showMessage(HINT, 15000)
        return self.background_editor

    def end_background_edit(self) -> None:
        frame = self.background_editor
        if frame is None:
            return
        self.background_editor = None
        self.view.editing_background = None
        frame.hide()
        frame.deleteLater()
        self.view.viewport().update()
        self.statusBar().clearMessage()
        self.view.setFocus()

    def _sync_background_editor(self, *_) -> None:
        if self.background_editor is not None:
            self.background_editor.sync()

    def delete_background(self, index: int) -> None:
        pics = self.controller.wb.sheet(self.current_sheet_id).backgrounds
        if not 0 <= index < len(pics):
            return
        if QMessageBox.question(self, "Delete", "Delete the picture behind the cells (%s)? (Undo restores it.)"
                                % pics[index].label()) == QMessageBox.Yes:
            self.end_background_edit()
            self._guard(lambda: self.controller.remove_background(self.current_sheet_id, index))

    # -------------------------------------------------------------- import
    def import_csv(self, path: Optional[str] = None) -> None:
        from .import_dialog import ImportCsvDialog

        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Import CSV / text", os.path.dirname(self.controller.path or ""),
                                                  "Delimited text (*.csv *.tsv *.txt *.dat *.s2p *.prn);;All files (*)")
        if not path:
            return
        cur = self.current_key()
        try:
            dlg = ImportCsvDialog(path, format_cell(cur[1], cur[2]) if cur else "A1", self)
        except OSError as exc:
            QMessageBox.critical(self, "Import", "Cannot read %s:\n%s" % (path, exc))
            return
        if dlg.exec() != ImportCsvDialog.Accepted:
            return
        dest = dlg.destination()
        if "ref" in dest:
            try:
                k = self.controller.wb.key(dest["ref"], self.current_sheet_id)
            except (KeyError, AddressError) as exc:
                QMessageBox.warning(self, "Import", "Invalid start cell: %s" % exc)
                return
            dest = {"sheet_id": k[0], "row": k[1], "col": k[2]}
        elif isinstance(dest.get("new_sheet"), str) and self.controller.wb.has_sheet_name(dest["new_sheet"]):
            dest["new_sheet"] = True  # make the name unique
        sid, shape, eff = self.controller.import_csv(path, dlg.options(), dest)
        self.select_cell((sid, dest.get("row", 0), dest.get("col", 0)))
        self.statusBar().showMessage("Imported %d rows \u00d7 %d columns from %s" % (shape[0], shape[1], os.path.basename(path)), 6000)

    # ------------------------------------------------------- drag and drop
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if not paths:
            return
        path = paths[0]
        if path.lower().endswith(".pysheet"):
            if self._confirm_discard():
                self.open_path(path)
        elif path.lower().endswith(".py"):
            self._guard(lambda: (self.controller.import_module_file(path), self.show_code(("module", os.path.splitext(os.path.basename(path))[0]))))
        else:
            self._guard(lambda: self.import_csv(path))
        event.acceptProposedAction()

    # -------------------------------------------------------------- charts
    def _latex_height(self, key, source: str):
        from pyshared.gui.latex import logical_size, render_latex

        style = self.controller.wb.style_of(key)
        image, _ = render_latex(source, (style.font_size or 10.0) * 1.25)
        return logical_size(image)[1] if image is not None else None

    def _charts_event(self, event) -> None:
        from pysheet.core.charts import chart_of

        if isinstance(event, (ev.FlagsChanged, ev.CellsChanged)):
            wb = self.controller.wb
            if any(chart_of(wb.cell(k)) is not None or k in self.overlays.items or k in self.chart_windows
                   for k in event.keys if self._sheet_exists(k[0])):
                self.overlays.rebuild()
                if self.charts_dock.isVisible():
                    self.charts_panel.refresh()
                for k in list(event.keys):
                    win = self.chart_windows.get(k)
                    if win is not None:
                        win.refresh_from_model()
        elif isinstance(event, ev.ResultsChanged):
            self.overlays.refresh_keys(event.keys)
            if self.charts_dock.isVisible():
                self.charts_panel.refresh_keys(event.keys)
            for k in event.keys:
                win = self.chart_windows.get(k)
                if win is not None:
                    win.canvas.cell = self.controller.wb.cell(k)
                    win.refresh_from_model()
        elif isinstance(event, ev.LayoutChanged):
            self.overlays.schedule()
            self._sync_background_editor()
        elif isinstance(event, ev.BackgroundsChanged) and event.sheet_id == self.current_sheet_id:
            self.view.backgrounds_changed()
            self._sync_background_editor()
        elif isinstance(event, ev.SheetsChanged):
            self.overlays.rebuild()

    def _sheet_exists(self, sid) -> bool:
        return any(s.id == sid for s in self.controller.wb.sheets)

    def select_cell(self, key, focus_grid: bool = True) -> None:
        ids = [s.id for s in self.controller.wb.sheets]
        if key[0] != self.current_sheet_id and key[0] in ids:
            self.tabs.setCurrentIndex(ids.index(key[0]))
        self.view.go_to(key[1], key[2])
        if focus_grid:
            self.view.setFocus()

    def insert_chart(self) -> None:
        from pysheet.core.charts import chart_code, detect_header, free_cell_right_of
        from pysheet.kernel.addressing import format_range

        region = self.view.bounding_region()
        if region is None:
            return
        sid = self.current_sheet_id
        if region[0] == region[2] and region[1] == region[3]:
            QMessageBox.information(self, "Insert chart", "Select the data to plot first (e.g. two columns: x and y).")
            return
        header = detect_header(self.controller.wb, sid, region)
        tr, tc = free_cell_right_of(self.controller.wb, sid, region)
        dlg = InsertChartDialog(format_range(*region), header, region[3] - region[1] + 1, format_cell(tr, tc), self)
        if dlg.exec() != InsertChartDialog.Accepted:
            return
        try:
            target = self.controller.wb.key(dlg.target.text().strip(), sid)
        except (KeyError, AddressError) as exc:
            QMessageBox.warning(self, "Insert chart", "Invalid chart cell: %s" % exc)
            return
        cell = self.controller.wb.cell(target)
        if cell is not None and not cell.is_blank:
            if QMessageBox.question(self, "Insert chart", "%s is not empty. Replace its content with the chart?"
                                    % format_cell(target[1], target[2])) != QMessageBox.Yes:
                return
        code = chart_code(self.controller.wb, sid, region, dlg.kind.currentData(), dlg.header.isChecked(),
                          dlg.x_first.isChecked(), dlg.title.text().strip())
        self.controller.insert_chart(target, code, {"title": dlg.title.text().strip() or None})
        self.select_cell(target)
        engine = self.controller.engine
        if engine.trusted and not engine.initialized and not engine._initializing:
            self.statusBar().showMessage("Chart inserted \u2013 press Run (F5) to draw it.", 6000)

    def _chart_key_for_action(self):
        from pysheet.core.charts import chart_of

        if self.overlays.selected is not None:
            return self.overlays.selected
        key = self.current_key()
        if key is not None and (chart_of(self.controller.wb.cell(key)) is not None
                                or is_image_cell(self.controller.wb.cell(key))):
            return key
        return None

    def _chart_action(self, action: str) -> None:
        key = self._chart_key_for_action()
        if key is None:
            QMessageBox.information(self, "Chart", "Select a chart (or a cell whose result is a figure) first.")
            return
        if action == "refresh":
            self.controller.engine.refresh_chart(key)
        elif action == "window":
            self.open_chart_window(key)

    def open_chart_window(self, key) -> None:
        win = self.chart_windows.get(key)
        if win is None:
            win = ChartWindow(self, key)
            self.chart_windows[key] = win
            win.destroyed.connect(lambda *_, k=key: self.chart_windows.pop(k, None))
        win.show()
        win.raise_()
        win.activateWindow()

    def delete_chart(self, key) -> None:
        from pysheet.core.charts import is_picture, is_textbox

        cell = self.controller.wb.cell(key)
        what = "text box" if is_textbox(cell) else "picture" if is_picture(cell) else "chart and its code"
        if QMessageBox.question(self, "Delete", "Delete the %s in %s? (Undo restores it.)"
                                % (what, format_cell(key[1], key[2]))) == QMessageBox.Yes:
            self.controller.delete_chart(key)

    # ------------------------------------------------ conditional formatting
    def conditional_formatting(self) -> Optional[list]:
        """Format → Conditional formatting: edit the current sheet's rules."""
        from PySide6.QtWidgets import QDialog

        from pysheet.kernel.addressing import format_range

        from .condformat_dialog import ConditionalFormatDialog

        sid = self.current_sheet_id
        sheet = self.controller.wb.sheet(sid)
        region = self.view.bounding_region()
        if region is None:
            key = self.current_key()
            region = (key[1], key[2], key[1], key[2]) if key else (0, 0, 0, 0)
        dlg = ConditionalFormatDialog(sheet.cond_formats, format_range(*region), dict(self.controller.engine.cf_errors),
                                      self, sheet.name)
        if self._exec_dialog(dlg) != QDialog.Accepted:
            return None
        self.controller.set_conditional_formats(sid, dlg.result)
        engine = self.controller.engine
        if dlg.result and not engine.trusted:
            self.statusBar().showMessage("Conditional formatting is Python: it is shown once the workbook is trusted.", 8000)
        elif dlg.result and not engine.initialized:
            self.statusBar().showMessage("Conditional formatting is evaluated after Run (F5).", 8000)
        return dlg.result

    # ------------------------------------------------------------ comments
    def _ask_comment(self, current: str, where: str) -> Optional[str]:
        """Multi-line comment dialog; None = cancelled (a method so tests can replace it)."""
        text, ok = QInputDialog.getMultiLineText(self, "Comment", "Comment on %s:" % where, current)
        return text if ok else None

    def edit_comment(self, key=None) -> None:
        from pysheet.core.charts import comment_of

        if key is None or isinstance(key, bool):
            key = self.overlays.selected or self.current_key()
        if key is None:
            return
        text = self._ask_comment(comment_of(self.controller.wb.cell(key)) or "", format_cell(key[1], key[2]))
        if text is not None:
            self.controller.set_comment(key, text)

    def _add_comment_actions(self, menu: QMenu, key) -> None:
        from pysheet.core.charts import comment_of

        has = bool(comment_of(self.controller.wb.cell(key)))
        menu.addAction("Edit comment\u2026" if has else "Add comment\u2026", lambda: self._guard(lambda: self.edit_comment(key)))
        if has:
            menu.addAction("Delete comment", lambda: self._guard(lambda: self.controller.set_comment(key, None)))

    # ----------------------------------------------------------- text boxes
    def insert_textbox(self) -> None:
        key = self.current_key()
        if key is None:
            return
        cell = self.controller.wb.cell(key)
        if cell is not None and not cell.is_blank:
            if QMessageBox.question(self, "Insert text box", "%s is not empty. Replace its content with a text box?"
                                    % format_cell(key[1], key[2])) != QMessageBox.Yes:
                return
        self.controller.insert_textbox(key)
        self.overlays.rebuild()
        item = self.overlays.items.get(key)
        if item is not None:
            item.begin_edit()

    def edit_textbox(self, key) -> None:
        self.overlays.rebuild()
        item = self.overlays.items.get(key)
        if item is not None and hasattr(item, "begin_edit"):
            item.begin_edit()

    def _textbox_menu(self, menu: QMenu, key) -> None:
        menu.addAction("Edit text", lambda: self.edit_textbox(key))
        menu.addAction("Open in cell editor", lambda: self.open_cell_editor(key))
        bg = menu.addMenu("Background")
        current = (self.controller.wb.cell(key).flags.get("textbox") or {}).get("background", "#ffffff")
        for value, label in (("#ffffff", "White"), ("#fff8c5", "Note yellow"), ("#e8f0fe", "Light blue"),
                             ("#e6f4ea", "Light green"), ("none", "Transparent")):
            act = bg.addAction(label, lambda v=value: self._guard(lambda: self._textbox_style(key, background=v)))
            act.setCheckable(True)
            act.setChecked(current == value)
        border = menu.addAction("Border", lambda: self._guard(lambda: self._textbox_style(
            key, border=not (self.controller.wb.cell(key).flags.get("textbox") or {}).get("border", True))))
        border.setCheckable(True)
        border.setChecked((self.controller.wb.cell(key).flags.get("textbox") or {}).get("border", True))
        self._add_comment_actions(menu, key)
        menu.addSeparator()
        menu.addAction("Delete text box", lambda: self.delete_chart(key))

    def _textbox_style(self, key, **style) -> None:
        cell = self.controller.wb.cell(key)
        self.controller.set_textbox(key, cell.value if isinstance(cell.value, str) else "", None, style=style)

    def chart_menu(self, key, global_pos) -> None:
        from pysheet.core.charts import chart_of

        ch = chart_of(self.controller.wb.cell(key)) or {}
        from pysheet.core.charts import is_picture

        picture = is_picture(self.controller.wb.cell(key))
        menu = QMenu(self)
        from pysheet.core.charts import is_textbox

        if is_textbox(self.controller.wb.cell(key)):
            self._textbox_menu(menu, key)
            self._exec_menu(menu, global_pos)
            return
        if picture:
            menu.addAction("Put picture in the cell", lambda: self._guard(lambda: self.controller.remove_chart_presentation(key)))
            menu.addAction("Send behind the cells", lambda: self._guard(lambda: self.send_picture_behind(key)))
        else:
            menu.addAction("\u27f3 Refresh", lambda: self.controller.engine.refresh_chart(key))
            menu.addAction("Open in cell editor", lambda: self.open_cell_editor(key))
            mode = menu.addMenu("Refresh mode")
            for m, label in (("auto", "Automatic (when data changes)"), ("manual", "Manual (Refresh only)")):
                act = mode.addAction(label, lambda m=m: self._guard(lambda: self.controller.set_chart_options(key, refresh=m)))
                act.setCheckable(True)
                act.setChecked(ch.get("refresh", "auto") == m)
        menu.addAction("Open in window", lambda: self.open_chart_window(key))
        if ch.get("placement") == "panel":
            menu.addAction("Show on sheet", lambda: self._guard(lambda: self.controller.set_chart_options(key, placement="sheet")))
        else:
            menu.addAction("Show in Charts panel only", lambda: (self._guard(
                lambda: self.controller.set_chart_options(key, placement="panel")), self.charts_dock.show(), self.charts_dock.raise_()))
        menu.addAction("Title\u2026", lambda: self._chart_title(key))
        self._add_comment_actions(menu, key)
        menu.addSeparator()
        cell = self.controller.wb.cell(key)
        value = cell.value if cell is not None and is_image_cell(cell) else None
        menu.addAction("Copy image", lambda: value is not None and QApplication.clipboard().setImage(_qimage(value)))
        menu.addAction("Save image\u2026", lambda: save_chart_png(self, value))
        menu.addSeparator()
        menu.addAction("Delete picture" if picture else "Delete chart", lambda: self.delete_chart(key))
        self._exec_menu(menu, global_pos)

    def insert_empty_chart(self) -> None:
        """A chart with editable starter code, opened in the cell editor."""
        from pysheet.core.charts import EMPTY_CHART_CODE

        key = self.current_key()
        if key is None:
            return
        cell = self.controller.wb.cell(key)
        if cell is not None and not cell.is_blank:
            if QMessageBox.question(self, "Insert chart", "%s is not empty. Replace its content with a chart?"
                                    % format_cell(key[1], key[2])) != QMessageBox.Yes:
                return
        self.controller.insert_chart(key, EMPTY_CHART_CODE)
        self.open_cell_editor(key)

    def _chart_title(self, key) -> None:
        from pysheet.core.charts import chart_of

        current = (chart_of(self.controller.wb.cell(key)) or {}).get("title", "")
        text, ok = QInputDialog.getText(self, "Chart title", "Title shown in the Charts panel and on the cell:", text=current)
        if ok:
            self._guard(lambda: self.controller.set_chart_options(key, title=text.strip() or None))

    def open_value_viewer(self, key) -> None:
        from .data_viewer import DataViewerWindow, is_tabular

        cell = self.controller.wb.cell(key)
        sheet = self.controller.wb.sheet(key[0])
        value = cell.value if cell is not None and not cell.is_blank else sheet.display_value(key[1], key[2])[1]
        if cell is not None and is_image_cell(cell):
            self.open_chart_window(key)
            return
        if value is None or not is_tabular(value) or isinstance(value, str):
            QMessageBox.information(self, "View value", "The value of %s is not an array, table or list." % format_cell(key[1], key[2]))
            return
        win = DataViewerWindow("%s!%s" % (sheet.name, format_cell(key[1], key[2])), value, self)
        win.show()

    # ------------------------------------------------------------ controls
    def _refresh_undo_panel(self) -> None:
        if self.undo_dock.isVisible():
            self.undo_panel.refresh()

    def _function_names(self):
        from .code_analysis import outline

        wb = self.controller.wb
        names = []
        sources = [wb.global_code] + [s.code for s in wb.sheets]
        for src in sources:
            names += [it.name for it in outline(src.splitlines()) if it.kind == "def" and it.depth == 0]
        for mod, src in wb.modules.items():
            names += ["%s.%s" % (mod, it.name) for it in outline(src.splitlines()) if it.kind == "def" and it.depth == 0]
        return sorted(dict.fromkeys(names))

    def insert_control(self, ctype: str) -> None:
        key = self.current_key()
        if key is None:
            return
        cell = self.controller.wb.cell(key)
        existing = control_of(cell)
        if existing is None and cell is not None and not cell.is_blank and cell.kind is not CellType.VALUE:
            if QMessageBox.question(self, "Insert control", "%s contains a %s. Replace it with a control?"
                                    % (format_cell(key[1], key[2]), cell.kind.value)) != QMessageBox.Yes:
                return
        self._control_dialog(key, dict(existing, type=ctype) if existing else {"type": ctype})

    def edit_control(self) -> None:
        key = self.current_key()
        if key is None:
            return
        existing = control_of(self.controller.wb.cell(key))
        if existing is None:
            QMessageBox.information(self, "Control properties", "The current cell has no control (use Insert).")
            return
        self._control_dialog(key, existing)

    def _control_dialog(self, key, spec) -> None:
        dlg = ControlDialog(spec, self._function_names(), format_cell(key[1], key[2]), self, spec.get("type", "button"))
        if dlg.exec() == ControlDialog.Accepted:
            self.controller.set_control(key, dlg.result_spec)
            self.view.viewport().update()

    def remove_control(self) -> None:
        key = self.current_key()
        if key is not None:
            self.controller.set_control(key, None)

    def _control_action(self, row: int, col: int, action: str, payload) -> None:
        key = (self.current_sheet_id, row, col)
        ctl = control_of(self.controller.wb.cell(key))
        if ctl is None:
            return
        if action == "press":
            self.press_button(key)
        elif action == "toggle":
            self.controller.toggle_checkbox(key)
        elif action == "set":
            self.controller.set_control_value(key, payload)
        elif action == "step":
            current = control_value(self.controller.wb, key, ctl)
            try:
                current = float(current)
            except (TypeError, ValueError):
                current = ctl["min"]
            self.controller.set_control_value(key, current + payload * ctl["step"])
        elif action == "dropdown":
            options = dropdown_options(self.controller.wb, key, ctl)
            current = control_value(self.controller.wb, key, ctl)
            menu = QMenu(self)
            if not options:
                act = menu.addAction("(no options)")
                act.setEnabled(False)
            for opt in options:
                act = menu.addAction(compact(opt))
                act.setCheckable(True)
                act.setChecked(opt == current)
                act.triggered.connect(lambda checked=False, o=opt: self._guard(lambda: self.controller.set_control_value(key, o)))
            rect = payload if payload is not None else self.view.visualRect(self.model.index(row, col))
            menu.setMinimumWidth(rect.width())
            self._exec_menu(menu, self.view.viewport().mapToGlobal(rect.bottomLeft()))

    def _exec_menu(self, menu: QMenu, pos) -> None:
        """Show a popup menu (separate method so tests can replace it)."""
        menu.exec(pos)

    def press_button(self, key) -> None:
        engine = self.controller.engine
        ctl = control_of(self.controller.wb.cell(key))
        if ctl is None:
            return
        if not has_code(ctl):
            self.statusBar().showMessage("This button has no callback (right-click \u25b8 Control properties).", 4000)
            return
        if not engine.trusted and not self._ask_trust():
            return
        if not engine.initialized and not engine._initializing:
            if QMessageBox.question(self, "Button", "Python definitions have not been run in this session.\n\n"
                                    "Run them now (Python \u25b8 Run) and then the button's callback?") != QMessageBox.Yes:
                return
            self.run_all()
        engine.press_button(key)

    # ---------------------------------------------------------------- code
    def _refresh_code_docks(self) -> None:
        for dock in self.findChildren(CodeDock):
            dock.refresh_scopes()

    def show_code(self, scope, line: Optional[int] = None) -> None:
        self.code_dock.show()
        self.code_dock.raise_()
        if scope != self.code_dock.scope:
            self.code_dock.set_scope(scope)
        if line is not None:
            self.code_dock.pane.editor.go_to_line(line)
        else:
            self.code_dock.pane.editor.setFocus()

    def open_code_window(self, scope) -> CodeDock:
        self.code_store.commit(scope)
        dock = CodeDock(self, self.code_store, scope, pinned=True)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        dock.setFloating(True)
        dock.resize(720, 560)
        dock.show()
        dock.pane.editor.setFocus()
        return dock

    def open_cell_editor(self, key=None) -> None:
        """Edit a cell (or the formula of a chart) in the cell editor panel."""
        if key is None or isinstance(key, bool):   # QAction.triggered passes a bool
            key = self.current_key()
        else:
            self.select_cell(key, focus_grid=False)
        if key is None:
            return
        self.cell_editor.show()
        self.cell_editor.raise_()
        self.cell_editor.load(key, force=not self.cell_editor.dirty or key == self.cell_editor.key)
        self.cell_editor.pane.editor.setFocus()

    def new_module(self) -> None:
        name, ok = QInputDialog.getText(self, "New module", "Module name (importable, e.g. rfutils):")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self.controller.wb.modules:
            QMessageBox.warning(self, "New module", "A module named %r already exists." % name)
            return
        self.controller.set_code("module", name, "\"\"\"Embedded module %s.\n\nImport it from definitions or formulas with:  import %s\n\"\"\"\n" % (name, name))
        self.show_code(("module", name))

    def import_module(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Python module", "", "Python files (*.py);;All files (*)")
        if not path:
            return
        name = os.path.splitext(os.path.basename(path))[0]
        if name in self.controller.wb.modules:
            if QMessageBox.question(self, "Import module", "Replace the existing module %r?" % name) != QMessageBox.Yes:
                return
        if not name.isidentifier():
            new, ok = QInputDialog.getText(self, "Import module", "%r is not a valid module name. Import as:" % name,
                                           text=name.replace("-", "_").replace(" ", "_"))
            if not ok:
                return
            name = new.strip()
        self.controller.import_module_file(path, name)
        self.show_code(("module", name))
        self.console.append("info", "Imported %s as embedded module %r (press Run to load it).\n" % (path, name))

    def module_paths_dialog(self) -> None:
        current = self.controller.wb.settings.get("module_paths") or []
        base = os.path.dirname(self.controller.path) if self.controller.path else "(save the workbook first)"
        text, ok = QInputDialog.getMultiLineText(
            self, "Module search paths",
            "Folders searched by import (one per line).\nRelative paths are relative to the workbook folder: %s\n"
            "Modules from these folders are re-imported on every Run." % base,
            "\n".join(current))
        if not ok:
            return
        paths = [line.strip() for line in text.splitlines() if line.strip()]
        self.controller.set_setting("module_paths", paths)
        missing = [p for p in self.controller.engine.module_paths() if not os.path.isdir(p)]
        if missing:
            QMessageBox.warning(self, "Module search paths", "These folders do not exist:\n" + "\n".join(missing))

    def focus_console(self) -> None:
        self.console_dock.show()
        self.console_dock.raise_()
        self.console.tabs.setCurrentIndex(0)
        self.console.input.setFocus()

    def run_console(self, source: str) -> None:
        self.console.echo(source)
        engine = self.controller.engine
        if not engine.trusted and not self._ask_trust():
            return
        if not engine.initialized and not engine._initializing:
            if QMessageBox.question(self, "Console", "Python definitions have not been run in this session.\n\n"
                                    "Run them now (Python \u25b8 Run) and then execute the input?") != QMessageBox.Yes:
                return
            self._guard(self.run_all)
        self._guard(lambda: engine.run_console(source, self.current_sheet_id))

    def navigate_to_location(self, loc) -> None:
        wb = self.controller.wb
        if loc.kind == "global":
            self.show_code(("global", None), loc.line)
        elif loc.kind == "sheet":
            try:
                self.show_code(("sheet", wb.sheet(loc.target).id), loc.line)
            except KeyError:
                pass
        elif loc.kind == "module":
            if loc.target in wb.modules:
                self.show_code(("module", loc.target), loc.line)
        elif loc.kind in ("cell", "script"):
            try:
                sheet, ref = wb.resolve(loc.target)
            except (KeyError, AddressError):
                return
            self.tabs.setCurrentIndex([s.id for s in wb.sheets].index(sheet.id))
            self.view.go_to(ref.r1, ref.c1)
            self.cell_editor.show()
            self.cell_editor.load((sheet.id, ref.r1, ref.c1), force=True)
            self.cell_editor.go_to_line(loc.line)

    # -------------------------------------------------------------- files
    def _confirm_discard(self) -> bool:
        self._writer.wait()   # a save in progress decides whether anything is unsaved
        if not self.controller.dirty:
            return True
        answer = QMessageBox.question(self, "Unsaved changes", "Save changes to %s?" % self.controller.title.lstrip("*"),
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Save:
            if not self.controller.path:
                return self.save_as(wait=True)
            return self._save_to(None, wait=True)
        return answer == QMessageBox.Discard

    def new_workbook(self) -> None:
        if self._confirm_discard():
            self.controller.new_workbook()

    def open_dialog(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open workbook", os.path.dirname(self.controller.path or ""), FILE_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        try:
            trusted = self.controller.open(path)
        except (WorkbookFileError, OSError) as exc:
            QMessageBox.critical(self, "Open workbook", "Cannot open %s:\n\n%s" % (path, exc))
            return
        log.info("opened %s (trusted=%s)", path, trusted)
        if not trusted:
            self.console.append("info", "Opened untrusted workbook: Python execution disabled.\n")
            if self.settings.get("prompt_trust_on_open") and self.controller.wb.has_executable_content():
                self.prompt_trust(path)

    def prompt_trust(self, path: Optional[str]) -> bool:
        from pysheet.security.trust import summarize

        from .release_dialogs import TrustPromptDialog

        dlg = TrustPromptDialog(path, summarize(self.controller.wb), self)
        if self._exec_dialog(dlg) == TrustPromptDialog.Accepted:
            self.controller.trust()
            self._update_trust_banner()
            log.info("trusted %s", path)
            return True
        return False

    def _exec_dialog(self, dlg) -> int:
        """Run a modal dialog (separate method so tests can replace it)."""
        return dlg.exec()

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for path in self.settings.get("recent_files") or []:
            self.recent_menu.addAction(path, lambda p=path: self._confirm_discard() and self.open_path(p))

    def save(self, wait: bool = False) -> bool:
        """Ctrl+S: saves in the background (wait=True blocks until written)."""
        if not self.controller.path:
            return self.save_as(wait=wait)
        return self._save_to(None, wait=wait)

    def wait_for_writes(self, timeout: float = 600.0) -> bool:
        """Block (processing events) until background saves are written."""
        return self._writer.wait(timeout)

    # ------------------------------------------------------------ export
    def _ask_save_path(self, title: str, default: str, filters: str) -> str:
        """Ask for a file to write (separate method so tests can replace it)."""
        path, _ = QFileDialog.getSaveFileName(self, title, default, filters)
        return path

    def _csv_options(self) -> Optional[dict]:
        from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout

        dlg = QDialog(self)
        dlg.setWindowTitle("Export CSV")
        form = QFormLayout(dlg)
        delim = QComboBox()
        for text, value in (("Semicolon ( ; )", ";"), ("Comma ( , )", ","), ("Tab", "\t")):
            delim.addItem(text, value)
        decimal = QComboBox()
        decimal.addItem("Point (3.14)", ".")
        decimal.addItem("Comma (3,14)", ",")
        formatted = QCheckBox("Write numbers as displayed (number formats)")
        form.addRow("Separator:", delim)
        form.addRow("Decimal mark:", decimal)
        form.addRow("", formatted)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        dlg.options = lambda: {"delimiter": delim.currentData(), "decimal": decimal.currentData(),
                               "formatted": formatted.isChecked()}
        if self._exec_dialog(dlg) != QDialog.Accepted:
            return None
        return dlg.options()

    def export_dialog(self, kind: str) -> Optional[str]:
        """Export the workbook (values as last calculated) to xlsx, csv or html."""
        from pysheet.persistence.export import export_csv, export_html, export_xlsx

        self.code_store.commit_all()
        base = os.path.splitext(os.path.basename(self.controller.path or "Untitled.pysheet"))[0]
        folder = os.path.dirname(self.controller.path) if self.controller.path else ""
        engine = self.controller.engine
        if engine.trusted and engine.initialized and any(
                c.state in (CalcState.PENDING, CalcState.RUNNING) for s in self.controller.wb.sheets for c in s.cells.values()
                if c.kind is CellType.FORMULA):
            self.statusBar().showMessage("Some formulas are still calculating; their last values are exported.", 6000)
        if kind == "csv":
            options = self._csv_options()
            if options is None:
                return None
            sheet_name = self.controller.wb.sheet(self.current_sheet_id).name
            path = self._ask_save_path("Export sheet as CSV", os.path.join(folder, "%s - %s.csv" % (base, sheet_name)),
                                       "CSV files (*.csv);;Text files (*.txt);;All files (*)")
        elif kind == "xlsx":
            path = self._ask_save_path("Export to Excel", os.path.join(folder, base + ".xlsx"), "Excel workbook (*.xlsx)")
        else:
            path = self._ask_save_path("Export to HTML", os.path.join(folder, base + ".html"), "HTML page (*.html *.htm)")
        if not path:
            return None
        try:
            if kind == "csv":
                export_csv(self.controller.wb, self.current_sheet_id, path, **options)
            elif kind == "xlsx":
                if not path.lower().endswith(".xlsx"):
                    path += ".xlsx"
                export_xlsx(self.controller.wb, path)
            else:
                from .textbox import markdown_to_html

                export_html(self.controller.wb, path, title=base, textbox_renderer=markdown_to_html)
        except OSError as exc:
            QMessageBox.critical(self, "Export", "Export failed:\n\n%s" % exc)
            return None
        self.statusBar().showMessage("Exported %s" % path, 5000)
        log.info("exported %s", path)
        return path

    def save_as(self, wait: bool = False) -> bool:
        path, _ = QFileDialog.getSaveFileName(self, "Save workbook", self.controller.path or "Untitled.pysheet", FILE_FILTER)
        if not path:
            return False
        return self._save_to(path, wait=wait)

    def _save_to(self, path: Optional[str], wait: bool = False) -> bool:
        """Save in the background: the workbook is snapshotted at once (fast);
        compressing, writing and verifying run on a worker thread so the user
        can keep working.  With *wait* (closing, switching files) the call
        returns when the file is written.  Returns False if saving failed or
        could not start."""
        self.code_store.commit_all()
        if self._writer.busy and not wait:
            self._save_again = path or self.controller.path or True
            self.statusBar().showMessage("Saving\u2026 (your latest changes are saved right after)")
            return True
        self._writer.wait()
        try:
            job = self.controller.prepare_save(path)
        except (OSError, WorkbookFileError, EditError) as exc:
            QMessageBox.critical(self, "Save workbook", "Saving failed; the previous file is unchanged.\n\n%s" % exc)
            return False
        self.statusBar().showMessage("Saving %s\u2026" % os.path.basename(job.path))
        self._saving_title = True
        self._update_title()
        self._writer.submit("save", job, lambda: self.controller.write_save(job))
        if wait:
            self._writer.wait()
            return self._last_save_ok
        return True

    def _write_finished(self, kind: str, job, error) -> None:
        """Back on the GUI thread after a background write."""
        if kind == "autosave":
            self._last_autosave_ok = error is None
            if error is None:
                self.statusBar().showMessage("Recovery copy saved", 2000)
            else:
                log.warning("autosave failed: %s", error)
            return
        self._saving_title = False
        if error is not None:
            self._last_save_ok = False
            self.statusBar().clearMessage()
            log.warning("save failed: %s", error)
            QMessageBox.critical(self, "Save workbook", "Saving failed; the previous file is unchanged.\n\n%s" % error)
            self._update_title()
            self._save_again = None
            return
        self._last_save_ok = True
        saved = self.controller.finish_save(job)
        self.statusBar().showMessage("Saved %s" % saved, 4000)
        if not self.controller.dirty:
            self.recovery.discard(self.controller.wb.id)
        log.info("saved %s", saved)
        self._update_title()
        again, self._save_again = self._save_again, None
        if again is not None and self.controller.dirty and job.workbook is self.controller.wb:
            self._save_to(None if again is True else again)

    def closeEvent(self, event) -> None:
        self.code_store.commit_all()
        self._writer.wait()   # let a background save finish first
        if not self._confirm_discard():
            event.ignore()
            return
        try:
            self.settings.data["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
            self.settings.data["window_state"] = bytes(self.saveState().toBase64()).decode()
            self.settings.save()
        except OSError:
            pass
        self._timer.stop()
        self._autosave.stop()
        self.controller.shutdown()
        self.recovery.discard_all_own()  # clean exit: nothing to recover
        log.info("closed normally")
        event.accept()

    # ------------------------------------------------------- recovery etc.
    def _apply_autosave_interval(self) -> None:
        minutes = float(self.settings.get("autosave_minutes") or 0)
        if minutes > 0:
            self._autosave.start(int(minutes * 60_000))
        else:
            self._autosave.stop()

    def autosave_now(self, wait: bool = False) -> bool:
        """Write a recovery snapshot if there are unsaved changes (in the
        background; *wait* blocks until it is on disk)."""
        ctl = self.controller
        if not ctl.dirty:
            return False
        if self._writer.busy:
            if not wait:
                return False   # a save is running: it covers the changes
            self._writer.wait()
            if not ctl.dirty:
                return False
        try:
            self.code_store.commit_all()
            job = self.recovery.prepare_snapshot(ctl.wb, ctl.path, ctl.engine.trusted)
        except Exception as exc:  # never let autosave disturb the user
            log.warning("autosave failed: %s", exc)
            return False
        self._writer.submit("autosave", job, lambda: self.recovery.write_snapshot(job))
        if wait:
            self._writer.wait()
            return self._last_autosave_ok
        return True

    def check_recovery(self) -> None:
        from .release_dialogs import RecoveryDialog

        entries = self.recovery.orphans()
        if not entries:
            return
        dlg = RecoveryDialog(entries, self)
        if self._exec_dialog(dlg) != RecoveryDialog.Accepted or dlg.choice is None:
            return
        action, entry = dlg.choice
        if action == "delete":
            self.recovery.delete(entry)
            return
        try:
            wb = self.recovery.load(entry)
        except (WorkbookFileError, OSError) as exc:
            QMessageBox.critical(self, "Recover", "The recovery copy cannot be opened:\n%s" % exc)
            return
        trusted = self.controller.restore_recovered(entry, wb)
        self.recovery.delete(entry)
        self.autosave_now(wait=True)  # immediately protect the restored work under this session
        log.info("restored recovery snapshot of %s (trusted=%s)", entry.original_path, trusted)
        self.statusBar().showMessage("Recovered %s \u2013 save it to keep the changes." % entry.title, 8000)

    def handle_exception(self, exc_type, exc, tb) -> None:
        """Last-resort handler for unexpected errors in the GUI."""
        import traceback

        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("unhandled exception:\n%s", text)
        saved = False
        try:
            saved = self.autosave_now(wait=True)
        except Exception:
            pass
        box = QMessageBox(QMessageBox.Critical, "Unexpected error",
                          "An internal error occurred: %s\n\n%s" % (exc, "Your unsaved work was saved to a recovery copy." if saved
                                                                      else "Please save your work."), parent=self)
        box.setDetailedText(text)
        self._exec_dialog(box)

    def preferences_dialog(self) -> None:
        from .release_dialogs import PreferencesDialog

        dlg = PreferencesDialog(self.settings, self)
        if self._exec_dialog(dlg) == PreferencesDialog.Accepted:
            dlg.apply()
            self.formula_bar.editor.set_expand_mode(self.settings.get("formula_bar_expand") or "editing")
            self._apply_autosave_interval()
            self.controller.engine.cancel_grace = float(self.settings.get("cancel_grace_seconds") or 5.0)

    def trusted_workbooks_dialog(self) -> None:
        from .release_dialogs import TrustedWorkbooksDialog

        self._exec_dialog(TrustedWorkbooksDialog(self.controller.trust_store, self))
        trusted_now = self.controller.trust_store.is_trusted(self.controller.wb)
        if self.controller.engine.trusted and not trusted_now and self.controller.path:
            QMessageBox.information(self, "Trusted workbooks", "The current workbook stays enabled for this session.")

    def run_self_test(self) -> None:
        from pysheet.app.selftest import run_self_test

        self.statusBar().showMessage("Running self-test\u2026")
        QApplication.processEvents()
        ok, report = run_self_test(self.controller.engine.environment())
        box = QMessageBox(QMessageBox.Information if ok else QMessageBox.Warning, "Self-test",
                          "All checks passed." if ok else "Some checks failed \u2013 see details.", parent=self)
        box.setDetailedText(report)
        self._exec_dialog(box)
        self.statusBar().clearMessage()

    def open_log_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from pysheet.app.logs import setup_logging

        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(setup_logging())))

    def about(self) -> None:
        import platform
        import sys as _sys

        import PySide6

        lines = ["PySheet %s" % __version__, "A Python-native spreadsheet.", "",
                 "Application Python %s (%s)" % (platform.python_version(), "portable build" if getattr(_sys, "frozen", False) else "source"),
                 "Qt / PySide6 %s" % PySide6.__version__,
                 "Workbook Python: %s" % self.controller.engine.environment().label, "",
                 "Trusted workbooks run arbitrary Python with your user permissions; trust is not a sandbox."]
        for mod in ("numpy", "pandas", "matplotlib"):
            try:
                lines.insert(4, "%s %s" % (mod, __import__(mod).__version__))
            except Exception:
                pass
        QMessageBox.about(self, "About PySheet", "\n".join(lines))


def is_image_cell(cell) -> bool:
    from pysheet.core.charts import is_image

    return cell is not None and cell.error is None and is_image(cell.value)


def _qimage(value):
    from .images import to_qimage

    return to_qimage(value)

