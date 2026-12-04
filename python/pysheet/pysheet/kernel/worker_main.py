"""PySheet worker process entry point.

Launched by the application as::

    <python> -c "<bootstrap>" <search path(s)> <role>

The search path argument holds the directories containing the ``pysheet``
and ``pyshared`` packages, joined with ``os.pathsep``.  The process host
(channel, output forwarding, interrupts) lives in :mod:`pyshared.kernel.host`;
this module plugs in PySheet's workbook :class:`~pysheet.kernel.session.Session`.
"""

from __future__ import annotations

from typing import List, Optional

from pyshared.kernel.host import WorkerHost, serve  # noqa: F401  (WorkerHost re-exported for tests)

from . import KERNEL_PROTOCOL_VERSION

ROLES = ("session", "pool")


def _session_factory(send, role: str):
    from .session import Session

    return Session(send, role=role)


def main(argv: Optional[List[str]] = None) -> int:
    return serve(_session_factory, argv, roles=ROLES, name="pysheet-kernel",
                 protocol_version=KERNEL_PROTOCOL_VERSION, start_delay_env="PYSHEET_TEST_KERNEL_START_DELAY")


BOOTSTRAP = (
    # No -I/-s/-E: the worker must see the same packages as the user's own
    # Python (user site-packages, PYTHONPATH).  Only the current directory is
    # dropped from the import path so stray files cannot shadow modules.
    "import os, sys; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; "
    "sys.path[0:0] = [p for p in sys.argv[1].split(os.pathsep) if p]; "
    "from pysheet.kernel.worker_main import main; "
    "raise SystemExit(main(sys.argv[2:]))"
)

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
