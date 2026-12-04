"""Messages between PyReport and its kernel (on top of :mod:`pyshared.kernel.protocol`).

Application -> worker
---------------------
``run``         {exec_id, block_id, code}            run a code block (block_id None: console input)
``fields``      {exec_id, items: [{key, expr, format}]}  evaluate inline fields
``context``     {files: {name: {path, id, kind, options}}, tables: {label: {header, rows, roles}}, verdict}
                the document's data, sent before code runs
``interrupt``   {exec_id}                            (shared) stop the running code
``complete``    {req, text}                          (shared) completions for the text before the cursor
``shutdown``                                          (shared)

Worker -> application
---------------------
``ready``       (shared) python version, packages
``stream``      (shared) {name, text, exec_id}        stdout / stderr
``output``      {exec_id, item} + blobs                one rich output (see below)
``run_done``    {exec_id, status, count}               status: ok | error | interrupted | cancelled
``fields_done`` {exec_id, values: {key: {text, state, error}}}   state: ok | error
``completions`` (shared) {req, prefix, items: [[name, kind]]}
``log``         (shared)

Output items (``item``)
-----------------------
``{"type": "text", "text"}``                          repr of a value / plain text
``{"type": "error", "text"}``                         a traceback, kernel frames removed
``{"type": "image", "format": "png"|"svg", "blob", "width", "height"}``   blob = index into blobs
``{"type": "table", "columns", "index", "rows", "shape", "truncated"}``   a DataFrame / Series
``{"type": "latex", "latex"}``                        math (``_repr_latex_``)
"""

from pyshared.kernel.protocol import (  # noqa: F401
    COMPLETE, COMPLETIONS, HELLO, INTERRUPT, LOG, PROGRESS, READY, SHUTDOWN, STREAM,
)

RUN = "run"
FIELDS = "fields"
CONTEXT = "context"
OUTPUT = "output"
RUN_DONE = "run_done"
FIELDS_DONE = "fields_done"

STATUS_OK = "ok"
STATUS_ERROR = "error"
STATUS_INTERRUPTED = "interrupted"
STATUS_CANCELLED = "cancelled"
