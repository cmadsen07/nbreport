"""PyReport worker process entry point (see :mod:`pyshared.kernel.host`)."""

from __future__ import annotations

from typing import List, Optional

from pyshared.kernel.host import serve

from . import KERNEL_PROTOCOL_VERSION


def _session_factory(send, role: str):
    from .session import NotebookSession

    return NotebookSession(send, role=role)


def main(argv: Optional[List[str]] = None) -> int:
    return serve(_session_factory, argv, roles=("session",), name="pyreport-kernel",
                 protocol_version=KERNEL_PROTOCOL_VERSION, start_delay_env="PYREPORT_TEST_KERNEL_START_DELAY")


BOOTSTRAP = (
    # The user's own Python, with its user site-packages and PYTHONPATH; only the
    # current directory is dropped from the import path so stray files cannot shadow modules.
    "import os, sys; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; "
    "sys.path[0:0] = [p for p in sys.argv[1].split(os.pathsep) if p]; "
    "from pyreport.kernel.worker_main import main; "
    "raise SystemExit(main(sys.argv[2:]))"
)

if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
