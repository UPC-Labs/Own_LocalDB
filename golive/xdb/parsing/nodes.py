"""The small data objects the parser produces and the engines consume."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Literal:
    """A value typed in a command, remembering how it was written."""
    kind: str      # number, string, bare, bool, null
    raw: str       # the text as typed (without quotes)
    value: object  # number, string, bool or None

    def json_value(self):
        """The value as a document (NoSQL) would store it."""
        return self.value


# ---- expressions used in SELECT lists, WHERE, HAVING, ORDER BY -------------
@dataclass(frozen=True)
class Col:
    name: str
    table: str = None   # the table or alias, when written as table.column

    @property
    def text(self):
        return f"{self.table}.{self.name}" if self.table else self.name


@dataclass(frozen=True)
class Star:
    table: str = None


@dataclass(frozen=True)
class Agg:
    func: str           # count, sum, avg, min, max
    arg: Col = None     # None means COUNT(*)
    distinct: bool = False

    @property
    def text(self):
        inner = "*" if self.arg is None else self.arg.text
        return f"{self.func.upper()}({'DISTINCT ' if self.distinct else ''}{inner})"


@dataclass(frozen=True)
class SelectItem:
    expr: object        # Col, Agg or Star
    alias: str = None


@dataclass
class Compare:
    left: object
    op: str             # = != < > <= >= like
    right: object


@dataclass
class InList:
    left: object
    values: list
    negate: bool = False


@dataclass
class IsNull:
    left: object
    negate: bool = False


@dataclass
class And:
    left: object
    right: object


@dataclass
class Or:
    left: object
    right: object


@dataclass
class Not:
    inner: object


@dataclass
class TableRef:
    name: str
    alias: str = None

    @property
    def key(self):
        return self.alias or self.name


@dataclass
class Join:
    kind: str           # inner or left
    table: TableRef
    on: object


@dataclass
class Command:
    kind: str
    args: dict = field(default_factory=dict)

    def __getitem__(self, key):
        return self.args[key]

    def get(self, key, default=None):
        return self.args.get(key, default)
