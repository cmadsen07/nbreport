"""The notebook session: one persistent namespace per document, Jupyter-style.

A code block runs as a module body in the shared namespace; when its last
statement is an expression, that value is displayed.  Matplotlib figures
left open by a block are shown and closed, as in an inline notebook.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import sys
import types
from typing import Any, Callable, Dict, List, Optional, Tuple

from pyshared.kernel import plotting
from pyshared.kernel.codeexec import format_user_traceback, register_source, short_error
from pyshared.kernel.completion import complete
from pyshared.kernel.values import ImageValue, bounded_repr

from . import protocol as P
from .data import DataContext

SendFn = Callable[..., None]

MAX_TABLE_ROWS = 200
MAX_TABLE_COLS = 50
MAX_TEXT = 100_000


def _module_root(obj: Any) -> str:
    return (type(obj).__module__ or "").split(".", 1)[0]


def code_filename(block_id: Optional[str], count: int) -> str:
    return "<code %s>" % (block_id or "console:%d" % count)


class _ReportModule(types.ModuleType):
    """``import report`` / the ``display`` function inside documents."""


class NotebookSession:
    def __init__(self, send: SendFn, role: str = "session"):
        self._send = send
        self.role = role
        self.current_exec_id: Optional[str] = None
        self.cancel_requested = False
        self.on_user_code_exit: Optional[Callable[[], None]] = None
        self._user_depth = 0
        self._blobs: List[bytes] = []
        self.count = 0
        self.context = DataContext()
        report = _ReportModule("report", "Functions for code in PyReport documents.")
        api = {"display": self.display, "data": self.context.data, "touchstone": self.context.touchstone,
               "table": self.context.table, "asset_path": self.context.asset_path, "verdict": self.context.verdict,
               "workbook": self.context.workbook}
        for name, fn in api.items():
            setattr(report, name, fn)
        sys.modules["report"] = report
        self.ns: Dict[str, Any] = {"__name__": "__main__", "__builtins__": builtins, "report": report, **api}

    # ------------------------------------------------------------ host interface
    @property
    def running_user_code(self) -> bool:
        return self._user_depth > 0

    def _enter(self) -> None:
        self._user_depth += 1

    def _leave(self) -> None:
        self._user_depth = max(0, self._user_depth - 1)
        if self._user_depth == 0 and self.on_user_code_exit is not None:
            self.on_user_code_exit()

    def progress_marker(self) -> int:
        return self.count

    def send(self, header: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
        self._send(header, blobs)

    def completions(self, header: Dict[str, Any]) -> Dict[str, Any]:
        prefix, items = complete(str(header.get("text") or ""), [self.ns, vars(builtins)])
        return {"type": P.COMPLETIONS, "req": header.get("req"), "prefix": prefix, "items": items}

    def handle(self, header: Dict[str, Any], blobs: List[bytes]) -> None:
        t = header.get("type")
        if t == P.RUN:
            self.run(header)
        elif t == P.FIELDS:
            self.fields(header)
        elif t == P.CONTEXT:
            self.context.update(header)

    # ------------------------------------------------------------ running code
    def run(self, header: Dict[str, Any]) -> None:
        exec_id = header.get("exec_id")
        self.current_exec_id = exec_id
        try:
            if self.cancel_requested:
                self.send({"type": P.RUN_DONE, "exec_id": exec_id, "status": P.STATUS_CANCELLED, "count": None})
                return
            self.count += 1
            status = self._run_code(str(header.get("code") or ""), header.get("block_id"))
            self.send({"type": P.RUN_DONE, "exec_id": exec_id, "status": status, "count": self.count})
        finally:
            self.current_exec_id = None

    def _compile(self, code: str, filename: str) -> Tuple[Optional[types.CodeType], Optional[types.CodeType]]:
        tree = ast.parse(code, filename, "exec")
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            last = ast.Expression(tree.body.pop().value)
        body = compile(tree, filename, "exec") if tree.body else None
        tail = compile(last, filename, "eval") if last is not None else None
        return body, tail

    def _run_code(self, code: str, block_id: Optional[str]) -> str:
        filename = code_filename(block_id, self.count)
        register_source(filename, code)
        try:
            body, tail = self._compile(code, filename)
        except SyntaxError as exc:
            # only the error and the line: the compiler's own frames mean nothing to the user
            import traceback

            self.output({"type": "error", "text": "".join(traceback.format_exception_only(type(exc), exc))})
            return P.STATUS_ERROR
        status = P.STATUS_OK
        value = None
        self._enter()
        try:
            if body is not None:
                exec(body, self.ns)
            if tail is not None:
                value = eval(tail, self.ns)
        except KeyboardInterrupt:
            status = P.STATUS_INTERRUPTED
            self.output({"type": "error", "text": "Interrupted."})
        except BaseException as exc:  # SystemExit included: it must not end the kernel
            status = P.STATUS_ERROR
            self.output({"type": "error", "text": format_user_traceback(exc)})
        finally:
            self._leave()
            try:
                sys.stdout.flush()
                sys.stderr.flush()
            except Exception:
                pass
        if status == P.STATUS_OK and value is not None:
            self.ns["_"] = value
            # like Jupyter, a trailing ";" hides the value; Matplotlib's return values
            # ([<Line2D ...>], Text(...)) are noise next to the figure that is shown anyway
            if not code.rstrip().endswith(";") and not _matplotlib_noise(value):
                self.display(value)
        self._show_open_figures(value)
        return status

    def _show_open_figures(self, shown: Any) -> None:
        """Figures a block left open (plt.plot without plt.show) are displayed and closed."""
        plt = sys.modules.get("matplotlib.pyplot")
        if plt is None:
            return
        try:
            numbers = list(plt.get_fignums())
        except Exception:
            return
        shown_fig = plotting.matplotlib_figure(shown) if shown is not None else None
        for num in numbers:
            try:
                fig = plt.figure(num)
                if fig is not shown_fig:
                    self.display(fig)
            except Exception as exc:
                self.output({"type": "error", "text": "Could not draw figure %s: %s" % (num, short_error(exc))})
        try:
            plt.close("all")
        except Exception:
            pass

    # ------------------------------------------------------------ outputs
    def output(self, item: Dict[str, Any], blobs: Optional[List[bytes]] = None) -> None:
        self.send({"type": P.OUTPUT, "exec_id": self.current_exec_id, "item": item}, blobs or [])

    def display(self, obj: Any, caption: Optional[str] = None, style: Optional[str] = None) -> None:
        """Show *obj* below the code block (figures, DataFrames, pictures, math, anything with a repr).

        ``style="measurement"`` shows a table with PASS / FAIL from its Min / Max / Measured columns.
        """
        item, blobs = self.encode(obj)
        if caption is not None:
            item["caption"] = str(caption)
        if style is not None and item.get("type") == "table":
            item["style"] = str(style)
        self.output(item, blobs)

    def encode(self, obj: Any) -> Tuple[Dict[str, Any], List[bytes]]:
        try:
            if isinstance(obj, str):
                return {"type": "text", "text": obj[:MAX_TEXT]}, []
            if plotting.renderable(obj) or isinstance(obj, ImageValue):
                img = plotting.render(obj)
                if img is not None:
                    return ({"type": "image", "format": img.format, "blob": 0, "width": img.width,
                             "height": img.height}, [img.data])
            table = self._table(obj)
            if table is not None:
                return table, []
            latex = getattr(type(obj), "_repr_latex_", None)
            if callable(latex):
                text = obj._repr_latex_()
                if isinstance(text, str) and text.strip():
                    return {"type": "latex", "latex": text.strip().strip("$").strip()}, []
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            return {"type": "error", "text": "Could not display %s: %s" % (type(obj).__name__, short_error(exc))}, []
        return {"type": "text", "text": bounded_repr(obj, MAX_TEXT)}, []

    @staticmethod
    def _table(obj: Any) -> Optional[Dict[str, Any]]:
        if _module_root(obj) != "pandas":
            return None
        name = type(obj).__name__
        if name == "Series":
            obj = obj.to_frame()
        elif name != "DataFrame":
            return None
        rows, cols = obj.shape
        part = obj.iloc[:MAX_TABLE_ROWS, :MAX_TABLE_COLS]

        def cell(v: Any) -> str:
            s = str(v)
            return s if len(s) <= 200 else s[:199] + "…"

        return {
            "type": "table",
            "columns": [cell(c) for c in part.columns],
            "index": [cell(i) for i in part.index],
            "rows": [[cell(v) for v in row] for row in part.itertuples(index=False, name=None)],
            "shape": [int(rows), int(cols)],
            "truncated": rows > MAX_TABLE_ROWS or cols > MAX_TABLE_COLS,
        }

    # ------------------------------------------------------------ fields
    def fields(self, header: Dict[str, Any]) -> None:
        exec_id = header.get("exec_id")
        self.current_exec_id = exec_id
        values: Dict[str, Dict[str, Any]] = {}
        try:
            for it in header.get("items") or []:
                if self.cancel_requested:
                    break
                key = str(it.get("key"))
                values[key] = self._field(str(it.get("expr") or ""), it.get("format"))
        finally:
            self.current_exec_id = None
        self.send({"type": P.FIELDS_DONE, "exec_id": exec_id, "values": values})

    def _field(self, expr: str, fmt: Optional[str]) -> Dict[str, Any]:
        filename = "<field>"
        self._enter()
        try:
            value = eval(compile(expr.strip(), filename, "eval"), self.ns)
            text = format(value, fmt) if fmt else str(value)
            return {"text": text[:10_000], "state": "ok"}
        except KeyboardInterrupt:
            return {"text": "", "state": "error", "error": "interrupted"}
        except BaseException as exc:
            return {"text": "", "state": "error", "error": short_error(exc)}
        finally:
            self._leave()


def _matplotlib_noise(value: Any) -> bool:
    """Matplotlib artists (not figures/axes, which are displayed as pictures) and lists of them."""
    items = value if isinstance(value, (list, tuple)) and value else [value]
    for v in items:
        if _module_root(v) != "matplotlib" or plotting.matplotlib_figure(v) is not None:
            return False
    return True


def code_hash(code: str) -> str:
    """Identifies the code an output was made from (stale detection)."""
    return hashlib.sha1(code.encode("utf-8")).hexdigest()[:16]
