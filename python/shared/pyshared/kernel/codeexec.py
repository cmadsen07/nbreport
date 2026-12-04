"""Compilation of cell code with Jupyter-style *last expression* semantics.

A formula body is compiled as the body of a hidden function so that

* the value of a trailing expression statement becomes the cell value,
* variables assigned inside the formula stay local to that evaluation,
* closures, lambdas and comprehensions see those locals correctly,
* an explicit ``return`` may be used for early exit.

The function is then bound to the sheet namespace with
``types.FunctionType`` so global lookups go through the layered namespaces.
"""

from __future__ import annotations

import ast
import linecache
import os
import sys
import traceback
import types
from collections import OrderedDict
from typing import FrozenSet, Optional, Tuple

# Directories whose frames are hidden from user tracebacks.  Applications
# register their own kernel packages with :func:`register_kernel_dir`.
_KERNEL_DIRS = {os.path.normcase(os.path.dirname(os.path.abspath(__file__)))}
_CACHE_MAX = 20_000
_cache: "OrderedDict[tuple, CompiledCell]" = OrderedDict()

CO_GENERATOR = 0x20
CO_COROUTINE = 0x80
CO_ASYNC_GENERATOR = 0x200


class CellSyntaxError(SyntaxError):
    pass


class CompiledCell:
    __slots__ = ("code", "names", "source", "filename", "empty")

    def __init__(self, code: Optional[types.CodeType], names: FrozenSet[str], source: str, filename: str, empty: bool):
        self.code = code
        self.names = names
        self.source = source
        self.filename = filename
        self.empty = empty

    def make_function(self, namespace: dict) -> types.FunctionType:
        assert self.code is not None
        return types.FunctionType(self.code, namespace, "<cell>")


def register_source(filename: str, source: str) -> None:
    """Make *source* available to ``linecache`` (and therefore tracebacks)."""
    lines = source.splitlines(True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    linecache.cache[filename] = (len(source), None, lines, filename)


def collect_names(code: types.CodeType) -> FrozenSet[str]:
    names = set(code.co_names)
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            names |= collect_names(const)
    return frozenset(names)


def _function_def(body, last, params=()) -> ast.FunctionDef:
    kwargs = dict(
        name="__cell__",
        args=ast.arguments(posonlyargs=[], args=[ast.arg(arg=p) for p in params], vararg=None, kwonlyargs=[],
                           kw_defaults=[], kwarg=None, defaults=[]),
        body=body,
        decorator_list=[],
        returns=None,
        lineno=1,
        col_offset=0,
        end_lineno=getattr(last, "end_lineno", None) or last.lineno,
        end_col_offset=0,
    )
    if sys.version_info >= (3, 12):
        kwargs["type_params"] = []
    return ast.FunctionDef(**kwargs)


def compile_cell(source: str, filename: str, params: Tuple[str, ...] = ()) -> CompiledCell:
    """Compile formula/script *source*; results are cached by (source, filename, params).

    *params* become positional parameters of the hidden function (e.g.
    ``("event",)`` for control callbacks)."""
    key = (source, filename, tuple(params))
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        register_source(filename, source)
        return hit
    register_source(filename, source)
    try:
        module = ast.parse(source, filename=filename, mode="exec")
    except SyntaxError as exc:
        raise CellSyntaxError(exc.msg, (filename, exc.lineno, exc.offset, exc.text)) from None
    if not module.body:
        compiled = CompiledCell(None, frozenset(), source, filename, True)
    else:
        body = list(module.body)
        last = body[-1]
        if isinstance(last, ast.Expr):
            body[-1] = ast.copy_location(ast.Return(value=last.value), last)
            body[-1].end_lineno = getattr(last, "end_lineno", last.lineno)
            body[-1].end_col_offset = getattr(last, "end_col_offset", 0)
        fn = _function_def(body, last, params)
        wrapper = ast.Module(body=[fn], type_ignores=[])
        ast.fix_missing_locations(wrapper)
        try:
            module_code = compile(wrapper, filename, "exec", dont_inherit=True)
        except SyntaxError as exc:
            raise CellSyntaxError(exc.msg, (filename, exc.lineno, exc.offset, exc.text)) from None
        fn_code = next(c for c in module_code.co_consts if isinstance(c, types.CodeType))
        if fn_code.co_flags & (CO_GENERATOR | CO_COROUTINE | CO_ASYNC_GENERATOR):
            raise CellSyntaxError("'yield' and 'await' are not allowed at the top level of a cell", (filename, 1, 0, None))
        compiled = CompiledCell(fn_code, collect_names(fn_code), source, filename, False)
    _cache[key] = compiled
    if len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return compiled


def compile_definitions(source: str, filename: str) -> types.CodeType:
    register_source(filename, source)
    return compile(source, filename, "exec", dont_inherit=True)


def defined_names(source: str) -> FrozenSet[str]:
    """Best-effort set of top-level names bound by definition code."""
    try:
        module = ast.parse(source)
    except SyntaxError:
        return frozenset()
    out = set()
    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                out.add((alias.asname or alias.name).partition(".")[0])
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for sub in ast.walk(t):
                    if isinstance(sub, ast.Name):
                        out.add(sub.id)
    return frozenset(out)


def register_kernel_dir(path: str) -> None:
    """Hide frames of modules in *path* from user tracebacks."""
    _KERNEL_DIRS.add(os.path.normcase(os.path.abspath(path)))


def _is_kernel_frame(filename: str) -> bool:
    try:
        return os.path.normcase(os.path.dirname(os.path.abspath(filename))) in _KERNEL_DIRS
    except Exception:
        return False


def format_user_traceback(exc: BaseException) -> str:
    """Format *exc* without the kernel's own frames."""
    te = traceback.TracebackException.from_exception(exc, capture_locals=False)
    _strip_kernel_frames(te)
    return "".join(te.format())


def _strip_kernel_frames(te: traceback.TracebackException) -> None:
    te.stack = traceback.StackSummary.from_list([f for f in te.stack if not _is_kernel_frame(f.filename)])
    if te.__cause__ is not None:
        _strip_kernel_frames(te.__cause__)
    if te.__context__ is not None:
        _strip_kernel_frames(te.__context__)


def short_error(exc: BaseException) -> str:
    text = "%s: %s" % (type(exc).__name__, exc) if str(exc) else type(exc).__name__
    return text if len(text) <= 300 else text[:299] + "…"
