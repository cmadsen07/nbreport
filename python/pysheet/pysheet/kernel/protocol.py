"""Message types exchanged between the application and worker processes.

All messages are JSON headers (see :mod:`framing`).  Cell keys travel as
``[sheet_id, row, col]`` lists; values travel as encoded trees whose blobs
are attached to the same frame.

Application -> worker
---------------------
``hello``            protocol handshake reply (role, options)
``load``             full workbook snapshot (sheets, cells, code)
``apply``            incremental changes: list of cell / sheet operations
``evaluate``         batch of formulas to evaluate: items [[key, gen, ...]],
                     plus the full pending set
``run_code``         execute definitions (global / sheet / module) – exec_id
``run_script``       execute a Script cell – exec_id
``interrupt``        raise KeyboardInterrupt in the running user code
``complete``         completion request (answered even while code runs)
``shutdown``         terminate cleanly

Worker -> application
---------------------
``ready``            sent once after start-up (python version, packages)
``result``           a formula result / error with dependencies
``needs``            a formula hit a dependency that is pending elsewhere
``batch_done``       end of an ``evaluate`` batch
``stream``           stdout / stderr text (exec_id may be null)
``progress``         progress report from user code
``run_done``         end of ``run_code`` (changed names, error)
``script_done``      end of ``run_script`` (edits or error + rollback count)
``log``              diagnostic message
"""

# Messages every kernel speaks (hello, interrupt, complete, shutdown, ready,
# stream, progress, completions, log) come from the shared core.
from pyshared.kernel.protocol import (  # noqa: F401
    COMPLETE, COMPLETIONS, HELLO, INTERRUPT, LOG, PROGRESS, READY, SHUTDOWN, STREAM,
)

LOAD = "load"
APPLY = "apply"
EVALUATE = "evaluate"
RUN_CODE = "run_code"
RUN_SCRIPT = "run_script"
RENDER = "render"              # re-render a live figure (resize / zoom)
IMAGE = "image"                # reply to RENDER
EVAL_FORMATS = "eval_formats"  # evaluate conditional formatting rules
FORMATS = "formats"            # reply to EVAL_FORMATS

RESULT = "result"
NEEDS = "needs"
BATCH_DONE = "batch_done"
RUN_DONE = "run_done"
SCRIPT_DONE = "script_done"

# Cell kinds shared by the model and the kernel mirror.
KIND_VALUE = "value"
KIND_FORMULA = "formula"
KIND_SCRIPT = "script"
KIND_LATEX = "latex"
CELL_KINDS = (KIND_VALUE, KIND_FORMULA, KIND_SCRIPT, KIND_LATEX)

# Error kinds.
ERR_EXCEPTION = "exception"
ERR_CYCLE = "cycle"
ERR_REF = "ref"
ERR_SPILL = "spill"
ERR_CANCELLED = "cancelled"
ERR_NOT_AVAILABLE = "not_available"
ERR_RUNTIME = "runtime"

# Code scopes.
SCOPE_GLOBAL = "global"
SCOPE_SHEET = "sheet"
SCOPE_MODULE = "module"
