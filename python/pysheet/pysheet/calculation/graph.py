"""Dynamic dependency graph.

Dependencies are *observed*: after every evaluation the runtime reports the
cells and ranges the formula read (plus the global names its code refers
to), and the graph replaces the formula's previous dependency set.  Reverse
indexes allow fast invalidation:

* cell reads   -> ``_rev_cells[key]``
* range reads  -> per sheet, per column bucket (wide ranges kept separately)
* names        -> ``_rev_names[name]``
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

Key = Tuple[str, int, int]
RangeKey = Tuple[str, int, int, int, int]

WIDE_RANGE = 64  # ranges wider than this many columns are scanned linearly


class FormulaDeps:
    __slots__ = ("cells", "ranges", "names")

    def __init__(self, cells: FrozenSet[Key] = frozenset(), ranges: Tuple[RangeKey, ...] = (), names: FrozenSet[str] = frozenset()):
        self.cells = cells
        self.ranges = ranges
        self.names = names


class DependencyGraph:
    def __init__(self) -> None:
        self._deps: Dict[Key, FormulaDeps] = {}
        self._rev_cells: Dict[Key, Set[Key]] = defaultdict(set)
        # sheet -> column -> list of (r1, r2, formula)
        self._rev_cols: Dict[str, Dict[int, List[Tuple[int, int, Key]]]] = defaultdict(lambda: defaultdict(list))
        # sheet -> list of (range, formula) for wide ranges
        self._rev_wide: Dict[str, List[Tuple[RangeKey, Key]]] = defaultdict(list)
        self._rev_names: Dict[str, Set[Key]] = defaultdict(set)

    # ---------------------------------------------------------------- edit
    def __contains__(self, key: Key) -> bool:
        return key in self._deps

    def deps(self, key: Key) -> Optional[FormulaDeps]:
        return self._deps.get(key)

    def formulas(self) -> Iterable[Key]:
        return self._deps.keys()

    def set(self, key: Key, cells: Iterable[Key], ranges: Iterable[RangeKey], names: Iterable[str] = ()) -> None:
        self.remove(key)
        d = FormulaDeps(frozenset(cells), tuple(dict.fromkeys(ranges)), frozenset(names))
        self._deps[key] = d
        for c in d.cells:
            self._rev_cells[c].add(key)
        for rng in d.ranges:
            sid, r1, c1, r2, c2 = rng
            if c2 - c1 + 1 > WIDE_RANGE:
                self._rev_wide[sid].append((rng, key))
            else:
                cols = self._rev_cols[sid]
                for col in range(c1, c2 + 1):
                    cols[col].append((r1, r2, key))
        for n in d.names:
            self._rev_names[n].add(key)

    def ensure(self, key: Key) -> None:
        """Register a formula with no known dependencies (yet)."""
        if key not in self._deps:
            self._deps[key] = FormulaDeps()

    def remove(self, key: Key) -> None:
        d = self._deps.pop(key, None)
        if d is None:
            return
        for c in d.cells:
            s = self._rev_cells.get(c)
            if s is not None:
                s.discard(key)
                if not s:
                    del self._rev_cells[c]
        for rng in d.ranges:
            sid, r1, c1, r2, c2 = rng
            if c2 - c1 + 1 > WIDE_RANGE:
                self._rev_wide[sid] = [(r, f) for (r, f) in self._rev_wide[sid] if f != key]
            else:
                cols = self._rev_cols[sid]
                for col in range(c1, c2 + 1):
                    lst = cols.get(col)
                    if lst:
                        cols[col] = [e for e in lst if e[2] != key]
                        if not cols[col]:
                            del cols[col]
        for n in d.names:
            s = self._rev_names.get(n)
            if s is not None:
                s.discard(key)
                if not s:
                    del self._rev_names[n]

    def remove_sheet(self, sheet_id: str) -> List[Key]:
        gone = [k for k in self._deps if k[0] == sheet_id]
        for k in gone:
            self.remove(k)
        return gone

    # --------------------------------------------------------------- query
    def readers_of(self, key: Key) -> Set[Key]:
        """Formulas that read *key* directly or through a range."""
        out = set(self._rev_cells.get(key, ()))
        sid, r, c = key
        cols = self._rev_cols.get(sid)
        if cols:
            for r1, r2, f in cols.get(c, ()):
                if r1 <= r <= r2:
                    out.add(f)
        for (rng, f) in self._rev_wide.get(sid, ()):
            if rng[1] <= r <= rng[3] and rng[2] <= c <= rng[4]:
                out.add(f)
        return out

    def readers_of_sheet(self, sheet_id: str) -> Set[Key]:
        out = set()
        for f, d in self._deps.items():
            if any(c[0] == sheet_id for c in d.cells) or any(r[0] == sheet_id for r in d.ranges):
                out.add(f)
        return out

    def users_of_names(self, names: Iterable[str]) -> Set[Key]:
        out: Set[Key] = set()
        for n in names:
            out |= self._rev_names.get(n, set())
        return out

    def transitive_readers(self, keys: Iterable[Key]) -> Set[Key]:
        """All formulas downstream of *keys* (excluding *keys* unless reached)."""
        seen: Set[Key] = set()
        queue = deque(keys)
        while queue:
            k = queue.popleft()
            for f in self.readers_of(k):
                if f not in seen:
                    seen.add(f)
                    queue.append(f)
        return seen

    def topo_order(self, subset: Iterable[Key]) -> List[Key]:
        """Order *subset* so known dependencies come first.

        Known cycles do not raise here: members are appended in a stable
        order and the runtime detects the actual cycle while evaluating.
        """
        subset = set(subset)
        indeg: Dict[Key, int] = {k: 0 for k in subset}
        out_edges: Dict[Key, List[Key]] = defaultdict(list)
        for k in subset:
            d = self._deps.get(k)
            if d is None:
                continue
            preds: Set[Key] = {c for c in d.cells if c in subset and c != k}
            for rng in d.ranges:
                sid, r1, c1, r2, c2 = rng
                if (r2 - r1 + 1) * (c2 - c1 + 1) <= len(subset):
                    for r in range(r1, r2 + 1):
                        for c in range(c1, c2 + 1):
                            p = (sid, r, c)
                            if p in subset and p != k:
                                preds.add(p)
                else:
                    for p in subset:
                        if p != k and p[0] == sid and r1 <= p[1] <= r2 and c1 <= p[2] <= c2:
                            preds.add(p)
            for p in preds:
                out_edges[p].append(k)
                indeg[k] += 1
        queue = deque(sorted(k for k, n in indeg.items() if n == 0))
        order: List[Key] = []
        while queue:
            k = queue.popleft()
            order.append(k)
            for nxt in out_edges.get(k, ()):
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        if len(order) < len(subset):
            done = set(order)
            order.extend(sorted(k for k in subset if k not in done))
        return order
