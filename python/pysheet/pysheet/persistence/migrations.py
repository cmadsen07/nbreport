"""Workbook format migrations.

Each migration upgrades the in-memory JSON *tree* (manifest, workbook,
settings, cache, sheets) from version N to N+1.  Binary payloads are not
migrated here; value-level changes must stay backward compatible in
:mod:`pyshared.kernel.values`.
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from pysheet.core.workbook import FORMAT_VERSION

Migration = Callable[[Dict[str, Any]], Dict[str, Any]]

MIGRATIONS: Dict[int, Migration] = {
    # 1: _v1_to_v2,
}


def migrate(tree: Dict[str, Any], version: int) -> Dict[str, Any]:
    while version < FORMAT_VERSION:
        step = MIGRATIONS.get(version)
        if step is None:
            raise ValueError("no migration from workbook format %d" % version)
        tree = step(tree)
        version += 1
    return tree
