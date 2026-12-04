"""Message types every kernel speaks, whatever its session type.

Application-specific protocols (``pysheet.kernel.protocol``, later
``pyreport.kernel.protocol``) import these and add their own.

Application -> worker
---------------------
``hello``            protocol handshake reply (role, options)
``interrupt``        raise KeyboardInterrupt in the running user code (exec_id)
``complete``         completion request (answered even while code runs)
``shutdown``         terminate cleanly

Worker -> application
---------------------
``ready``            sent once after start-up (python version, packages)
``stream``           stdout / stderr text (exec_id may be null)
``progress``         progress report from user code
``completions``      reply to ``complete``
``log``              diagnostic message
"""

HELLO = "hello"
INTERRUPT = "interrupt"
COMPLETE = "complete"          # handled on the worker's reader thread
SHUTDOWN = "shutdown"

READY = "ready"
STREAM = "stream"
PROGRESS = "progress"
COMPLETIONS = "completions"
LOG = "log"
