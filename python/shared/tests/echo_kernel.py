"""A minimal kernel for testing the shared worker host end to end.

Messages: ``exec`` runs ``code`` and replies ``done`` (with ``error`` on failure).
"""

from __future__ import annotations

import sys
import traceback

from pyshared.kernel.host import serve

BOOTSTRAP = (
    "import os, sys; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; "
    "sys.path[0:0] = [p for p in sys.argv[1].split(os.pathsep) if p]; "
    "from echo_kernel import main; raise SystemExit(main(sys.argv[2:]))"
)


class EchoSession:
    def __init__(self, send, role: str = "session"):
        self.send = send
        self.role = role
        self.current_exec_id = None
        self.running_user_code = False
        self.cancel_requested = False
        self.on_user_code_exit = None
        self.ns = {}

    def completions(self, header):
        prefix = header.get("text", "")
        return {"type": "completions", "items": sorted(n for n in self.ns if n.startswith(prefix))}

    def handle(self, header, blobs):
        if header.get("type") != "exec":
            return
        self.current_exec_id = header.get("exec_id")
        error = None
        self.running_user_code = True
        try:
            exec(compile(header["code"], "<cell>", "exec"), self.ns)
        except KeyboardInterrupt:
            error = "interrupted"
        except Exception:
            error = traceback.format_exc()
        finally:
            self.running_user_code = False
            if self.on_user_code_exit is not None:
                self.on_user_code_exit()
        sys.stdout.flush()
        self.send({"type": "done", "exec_id": self.current_exec_id, "error": error})
        self.current_exec_id = None


def main(argv=None) -> int:
    return serve(EchoSession, argv, name="echo-kernel", protocol_version=7)
