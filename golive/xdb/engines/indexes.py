"""In-memory lookup tables (indexes) that let a query skip reading every row.

Which columns are indexed: PRIMARY KEY and UNIQUE columns automatically, plus any
column you add with  INDEX table (column).  Only the list of columns is saved in the
file. The lookup tables themselves are built in memory the first time they are needed.
"""
from .rules import unique_columns
from .values import cmp_key


class TableIndex:
    def __init__(self, table):
        self.table = table
        self.maps = {}        # column -> {value key: [row positions]}
        self.dirty = True

    def columns(self):
        cols = list(unique_columns(self.table))
        for c in self.table.get("indexes", []):
            if c not in cols:
                cols.append(c)
        return [c for c in cols if c in self.table["columns"]]

    def has(self, col):
        return col in self.columns()

    def invalidate(self):
        self.dirty = True

    def _ensure(self):
        wanted = self.columns()
        if self.dirty or set(self.maps) != set(wanted):
            self.maps = {c: {} for c in wanted}
            self._add(0)
            self.dirty = False

    def _add(self, start):
        for col, mapping in self.maps.items():
            idx = self.table["columns"].index(col)
            for pos in range(start, len(self.table["data"])):
                v = self.table["data"][pos][idx]
                if v is not None:
                    mapping.setdefault(cmp_key(v), []).append(pos)

    def lookup(self, col, values):
        """Row positions (ascending) whose column equals one of the values."""
        self._ensure()
        mapping = self.maps[col]
        found = set()
        for v in values:
            if v is not None:
                found.update(mapping.get(cmp_key(v), ()))
        return sorted(found)

    def contains(self, col, value):
        self._ensure()
        return cmp_key(value) in self.maps[col]

    def rows_appended(self, start):
        """Call after rows were added at the end, so the index stays current without a rebuild."""
        if not self.dirty:
            self._ensure()
            self._add(start)
