# pyshared

The shared core of PyReport (it was first taken out of PySheet, which is no longer part of this kit). It holds the parts that have nothing to do with spreadsheets or reports in particular.

| Package | Contents |
|---|---|
| `pyshared.kernel` | Runs inside worker processes, also in user-selected interpreters (Python 3.9+, standard library only): `framing` (binary message frames), `protocol` (base message types), `host` (worker host: private protocol channel, stdout/stderr forwarding, interrupts; `serve(session_factory)`), `values` (allow-listed value encoding, no pickle), `plotting` (Matplotlib and `_repr_png_` capture), `completion`, `csvio`, `codeexec` (last-expression compilation, user tracebacks) |
| `pyshared.runtime` | `environment` (`KernelSpec`, interpreter resolution, probing, discovery, worker command lines), `process` (`WorkerProcess`) |
| `pyshared.security` | `trust`: `TrustStore` and fingerprints of any document with `id`, `has_executable_content()` and `executable_items()` |
| `pyshared.persistence` | `container`: atomic, verified ZIP writing with the network-share fallback; allow-listed, size-bounded `Archive` reading |
| `pyshared.app` | `paths` (`AppIdentity`, portable mode), `settings` (`JsonSettings`), `logs`, `recovery` (autosave snapshots, orphan detection) |
| `pyshared.gui` | `latex` (MathText rendering to `QImage`) |

An application plugs in its own pieces: a session class for the worker host, a `KernelSpec`, an `AppIdentity`, settings defaults, and the allow-list and loader for its file format. See `pyreport/pyreport/kernel/worker_main.py` and `pyreport/pyreport/app/paths.py` for PyReport's.

Rules (checked by `tests/test_core.py`): nothing here imports `pysheet` or `pyreport`, and `pyshared.kernel` imports only the standard library at module level and parses as Python 3.9.

```bash
pip install -e ./shared[dev]
cd shared && pytest      # set PYSHARED_TEST_PYTHON to also run a worker in an external interpreter
```
