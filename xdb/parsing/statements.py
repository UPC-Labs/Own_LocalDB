"""One method per command (CREATE, MAKE, SELECT, ...). Checks syntax only."""
from ..constants import DB_RE, EXPORT_FORMATS, FILE_RE, NAME_RE, SUPPORTED_TYPES
from ..errors import XdbError
from .cursor import TokenCursor, describe
from .documents import parse_documents
from .expressions import is_aggregate_next, parse_aggregate, parse_expr
from .nodes import Command, Join, SelectItem, Star, TableRef
from .tanglish import canonical

NOSQL_ONLY = {"delete", "count"}

# words that end a table name, so they are not mistaken for an alias
CLAUSE_WORDS = {"where", "group", "order", "limit", "offset", "having", "join", "inner", "left", "outer", "on", "set"}


class StatementParser:
    def __init__(self, tokens, mode):
        self.c = TokenCursor(tokens)
        self.mode = mode

    def parse(self):
        c = self.c
        tok = c.peek()
        if tok is None:
            raise XdbError("Empty command.")
        word = canonical(tok.value) if tok.kind == "WORD" else ""
        handler = getattr(self, f"_cmd_{word}", None) if word.isalpha() else None
        if handler is None or (word in NOSQL_ONLY and self.mode != "nosql"):
            names = "CREATE, SHOW, USE, REMOVE, MAKE, INCLUDE, SELECT, UPDATE, EXCLUDE, EXPORT, IMPORT, INDEX, UNINDEX, DESCRIBE, EXPLAIN, BEGIN, COMMIT, ROLLBACK, EXIT"
            if self.mode == "nosql":
                names += ", DELETE, COUNT"
            raise XdbError(f"Unknown command {describe(tok)}. Available commands: {names}.")
        c.i += 1
        cmd = handler()
        c.finish()
        return cmd

    # ---- database-level commands ---------------------------------------
    def _cmd_create(self):
        self.c.expect_word("database")
        return Command("create_db", {"name": self.c.ident("a database name", DB_RE)})

    def _cmd_show(self):
        which = self.c.accept_word("databases", "tables", "indexes")
        if not which:
            raise XdbError("Use SHOW DATABASES, SHOW TABLES or SHOW INDEXES table_name.")
        if which == "indexes":
            return Command("show_indexes", {"table": self.c.ident("a table name")})
        return Command("show_databases" if which == "databases" else "show_tables")

    def _cmd_use(self):
        return Command("use", {"name": self.c.ident("a database name", DB_RE)})

    def _cmd_remove(self):
        return Command("remove_db", {"name": self.c.ident("a database name", DB_RE)})

    def _cmd_exit(self):
        if self.c.at_end():
            raise XdbError("Use EXIT database_name to leave a database. Type 'exit' alone at the prompt to quit.")
        return Command("exit_db", {"name": self.c.ident("a database name", DB_RE)})

    def _cmd_export(self):
        c = self.c
        db = c.ident("a database name", DB_RE)
        c.expect_word("as")
        fname = c.ident("a file name", FILE_RE)
        c.expect_word("in")
        ftok = c.next()
        fmt = ftok.value.upper() if ftok.kind == "WORD" else ""
        if fmt not in EXPORT_FORMATS:
            raise XdbError("Error: Unsupported file format. Use CSV, JSON, MYSQL, POSTGRES, SQLITE, MONGO or XML.")
        return Command("export", {"db": db, "file": fname, "fmt": fmt})

    def _cmd_import(self):
        c = self.c
        fname = c.ident("a file name", FILE_RE)
        into = None
        if c.accept_word("into"):
            into = c.ident("a table name")
        return Command("import", {"file": fname, "into": into})

    def _cmd_begin(self):
        self.c.accept_word("transaction")
        return Command("begin")

    def _cmd_commit(self):
        return Command("commit")

    def _cmd_rollback(self):
        return Command("rollback")

    def _cmd_describe(self):
        return Command("describe", {"table": self.c.ident("a table name")})

    def _cmd_index(self):
        c = self.c
        table = c.ident("a table name")
        paren = c.accept_sym("(")
        column = c.ident("a column name")
        if paren:
            c.expect_sym(")")
        return Command("create_index", {"table": table, "column": column})

    def _cmd_unindex(self):
        c = self.c
        table = c.ident("a table name")
        paren = c.accept_sym("(")
        column = c.ident("a column name")
        if paren:
            c.expect_sym(")")
        return Command("drop_index", {"table": table, "column": column})

    def _cmd_explain(self):
        c = self.c
        if not c.accept_word("select"):
            raise XdbError("EXPLAIN works with SELECT, e.g. EXPLAIN SELECT * FROM students WHERE id = 1;")
        return Command("explain", {"select": self._cmd_select()})

    # ---- table and data commands ---------------------------------------
    def _cmd_make(self):
        c = self.c
        name = c.ident("a table name")
        if self.mode == "nosql":
            return Command("make", {"table": name})
        c.expect_sym("(")
        columns = []
        rules = {"primary_key": None, "unique": [], "not_null": [], "defaults": {}, "auto": None}
        while True:
            col = c.ident("a column name")
            ttok = c.next()
            if ttok.kind != "WORD" or ttok.value.upper() not in SUPPORTED_TYPES:
                raise XdbError(
                    f"Unsupported data type {describe(ttok)} for column '{col}'. "
                    f"Supported types: {', '.join(SUPPORTED_TYPES)}"
                )
            if col in [existing for existing, _ in columns]:
                raise XdbError(f"Column '{col}' is defined twice.")
            ctype = ttok.value.upper()
            columns.append((col, ctype))
            self._column_rules(col, ctype, rules)
            if c.accept_sym(","):
                continue
            c.expect_sym(")")
            break
        return Command("make", {"table": name, "columns": columns, "rules": rules})

    def _column_rules(self, col, ctype, rules):
        """PRIMARY KEY, NOT NULL, UNIQUE, DEFAULT value, AUTO_INCREMENT, in any order."""
        c = self.c
        while True:
            if c.accept_word("primary"):
                c.expect_word("key")
                if rules["primary_key"] is not None:
                    raise XdbError("Only one PRIMARY KEY column is supported per table.")
                rules["primary_key"] = col
            elif c.accept_word("not"):
                c.expect_word("null")
                rules["not_null"].append(col)
            elif c.accept_word("unique"):
                rules["unique"].append(col)
            elif c.accept_word("default"):
                lit = c.literal()
                if lit.kind == "bare" and lit.raw.lower() in ("current_timestamp", "now"):
                    if ctype != "TIMESTAMP":
                        raise XdbError(f"DEFAULT {lit.raw.upper()} only works on TIMESTAMP columns.")
                    rules["defaults"][col] = "now"
                else:
                    rules["defaults"][col] = lit
            elif c.accept_word("auto_increment", "autoincrement"):
                if rules["auto"] is not None:
                    raise XdbError("Only one AUTO_INCREMENT column is supported per table.")
                rules["auto"] = col
            else:
                return

    def _cmd_include(self):
        c = self.c
        name = c.ident("a table name")
        if self.mode == "nosql":
            return Command("include", {"table": name, "docs": parse_documents(c)})
        columns = self._insert_column_list()
        rows = []
        while True:
            c.expect_sym("(")
            values = [c.literal()]
            while c.accept_sym(","):
                values.append(c.literal())
            c.expect_sym(")")
            rows.append(values)
            if not c.accept_sym(","):
                break
        return Command("include", {"table": name, "rows": rows, "columns": columns})

    def _insert_column_list(self):
        """Reads  (a, b) VALUES  if present, so columns can be left out (they get their DEFAULT)."""
        c = self.c
        if not c.is_sym("("):
            return None
        depth, k = 0, 0
        while True:
            tok = c.peek(k)
            if tok is None:
                return None
            if tok.kind == "SYMBOL" and tok.value == "(":
                depth += 1
            elif tok.kind == "SYMBOL" and tok.value == ")":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        if not c.is_word("values", k=k + 1):
            return None
        c.expect_sym("(")
        columns = [c.ident("a column name")]
        while c.accept_sym(","):
            columns.append(c.ident("a column name"))
        c.expect_sym(")")
        c.expect_word("values")
        if len(set(columns)) != len(columns):
            raise XdbError("A column is listed twice in the INSERT.")
        return columns

    # ---- SELECT ----------------------------------------------------------
    def _table_ref(self):
        c = self.c
        name = c.ident("a table name")
        alias = None
        if c.accept_word("as"):
            alias = c.ident("an alias")
        else:
            tok = c.peek()
            if tok is not None and tok.kind == "WORD" and canonical(tok.value) not in CLAUSE_WORDS:
                alias = c.ident("an alias")
        return TableRef(name, alias)

    def _select_items(self):
        c = self.c
        if c.accept_word("all"):
            return [SelectItem(Star())]
        items = []
        while True:
            tok = c.peek()
            if tok is not None and tok.kind == "WORD" and tok.text == "*":
                c.i += 1
                items.append(SelectItem(Star()))
            elif tok is not None and tok.kind == "WORD" and tok.text.endswith(".*") and NAME_RE.match(tok.text[:-2]):
                c.i += 1
                items.append(SelectItem(Star(tok.text[:-2])))
            else:
                expr = parse_aggregate(c) if is_aggregate_next(c) else c.column_ref()
                alias = c.ident("an alias") if c.accept_word("as") else None
                items.append(SelectItem(expr, alias))
            if not c.accept_sym(","):
                return items

    def _cmd_select(self):
        c = self.c
        distinct = bool(c.accept_word("distinct"))
        items = self._select_items()
        c.expect_word("from")
        table = self._table_ref()
        joins = []
        while c.is_word("join", "inner", "left"):
            kind = "inner"
            word = c.accept_word("inner", "left")
            if word == "left":
                kind = "left"
                c.accept_word("outer")
            elif word == "inner":
                pass
            c.expect_word("join")
            ref = self._table_ref()
            c.expect_word("on")
            joins.append(Join(kind, ref, parse_expr(c, bare_is_column=True)))
        where = having = limit = None
        group, order, offset = [], [], 0
        seen = set()

        def once(name):
            if name in seen:
                raise XdbError(f"{name.upper()} was given twice.")
            seen.add(name)

        while not c.at_end():
            if c.accept_word("where"):
                once("where")
                where = parse_expr(c)
            elif c.accept_word("group"):
                once("group by")
                c.expect_word("by")
                group = [c.column_ref()]
                while c.accept_sym(","):
                    group.append(c.column_ref())
            elif c.accept_word("having"):
                once("having")
                having = parse_expr(c)
            elif c.accept_word("order"):
                once("order by")
                c.expect_word("by")
                while True:
                    tok = c.peek()
                    if tok is not None and tok.kind == "NUMBER" and isinstance(tok.value, int):
                        term = c.next().value           # ORDER BY 2 = the second selected column
                    elif is_aggregate_next(c):
                        term = parse_aggregate(c)
                    else:
                        term = c.column_ref()
                    direction = c.accept_word("asc", "desc") or "asc"
                    order.append((term, direction))
                    if not c.accept_sym(","):
                        break
            elif c.accept_word("limit"):
                once("limit")
                limit = self._count_number("LIMIT")
                if c.accept_sym(","):                   # LIMIT offset, count (MySQL style)
                    offset, limit = limit, self._count_number("LIMIT")
            elif c.accept_word("offset"):
                once("offset")
                offset = self._count_number("OFFSET")
            else:
                break
        return Command("select", {"table": table, "joins": joins, "items": items, "distinct": distinct,
                                  "where": where, "group": group, "having": having,
                                  "order": order, "limit": limit, "offset": offset})

    def _count_number(self, what):
        tok = self.c.next()
        if tok.kind != "NUMBER" or not isinstance(tok.value, int) or tok.value < 0:
            raise XdbError(f"{what} needs a whole number like 10, but found {describe(tok)}.")
        return tok.value

    def _cmd_update(self):
        c = self.c
        table = c.ident("a table name")
        c.expect_word("set")
        assigns = []
        while True:
            col = c.ident("a column name")
            c.expect_sym("=")
            assigns.append((col, c.literal()))
            if not c.accept_sym(","):
                break
        if not c.accept_word("where"):
            raise XdbError("UPDATE needs a WHERE clause, e.g. UPDATE table SET field = value WHERE id = 1;")
        return Command("update", {"table": table, "assigns": assigns, "where": parse_expr(c)})

    def _cmd_exclude(self):
        c = self.c
        if c.accept_word("from"):
            table = c.ident("a table name")
            if c.accept_word("where"):
                return Command("exclude", {"table": table, "mode": "delete", "where": parse_expr(c)})
            return Command("exclude", {"table": table, "mode": "truncate"})
        table = c.ident("a table name")
        if c.is_word("where"):
            raise XdbError("To remove rows use: EXCLUDE FROM table_name WHERE column = value;")
        return Command("exclude", {"table": table, "mode": "drop"})

    def _cmd_delete(self):
        c = self.c
        field_name = None
        if not c.accept_word("from"):
            field_name = c.ident("a field name")
            c.expect_word("from")
        table = c.ident("a table name")
        if not c.accept_word("where"):
            raise XdbError("Syntax error. Usage: DELETE [field] FROM table_name WHERE condition;")
        return Command("delete", {"table": table, "field": field_name, "where": parse_expr(c)})

    def _cmd_count(self):
        return Command("count", {"table": self.c.ident("a table name")})
