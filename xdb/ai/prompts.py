"""Prompt text sent to the AI. Only the *shape* of the database (names, types, rules) is included, never rows."""

SQL_GRAMMAR = """\
You write commands for "xdb", a small SQL-style database. Use ONLY this syntax:
  make t (col TYPE [PRIMARY KEY] [AUTO_INCREMENT] [NOT NULL] [UNIQUE] [DEFAULT v], ...)   TYPE is INT, FLOAT, TEXT or TIMESTAMP
  include t (v1, v2, ...), (v1, v2, ...)            or   include t (col1, col2) values (v1, v2)
  select [distinct] cols|* from t [alias] [join|left join t2 on a.x = b.y] [where ...] [group by ...] [having ...] [order by col [desc]] [limit n [offset m]]
  update t set col = v, ... where condition          (WHERE is required)
  exclude from t where condition                     (deletes matching rows)
  exclude from t                                     (deletes ALL rows)
  exclude t                                          (drops the whole table)
  index t (col)      unindex t (col)      show indexes t      describe t      show tables
Strings use single quotes: 'abc'. Use null for no value. Conditions: = != < > <= >= like in (..) between a and b is null is not null and or not.
Aggregates: count(*) sum(c) avg(c) min(c) max(c), with 'as' for names. There are no foreign keys, subqueries, ALTER or CASE.
"""

NOSQL_GRAMMAR = """\
You write commands for "xdb" in its document (MongoDB-style) mode. Use ONLY this syntax:
  make t                                             (new collection)
  include t {"name": "Ravi", "age": 20}              or a list: include t [{...}, {...}]
  select cols|* from t [where ...] [group by ...] [order by col [desc]] [limit n]
  update t set field = v where condition             (WHERE is required)
  delete field from t where condition                (sets that field to null on matching records)
  delete from t where condition                      (removes matching records)
  exclude from t where condition     exclude from t (removes ALL records)     exclude t (drops the collection)
  count t     describe t     show tables
Strings use single quotes in conditions: where name = 'Ravi'. Conditions: = != < > <= >= like in (..) between a and b is null and or not.
"""

RULES = """\
Rules:
- The person may write in English, Tamil, or Tanglish (Tamil in English letters). Understand all of them.
- Reply with ONE JSON object and nothing else: {"commands": ["cmd1", "cmd2"], "explanation": "one or two plain sentences"}
- Use at most 5 commands. Never invent table or column names: use only the schema below.
- Never use CREATE DATABASE, USE, REMOVE, EXIT, IMPORT, EXPORT, BEGIN, COMMIT or ROLLBACK.
- If the request cannot be done with the syntax above, return {"commands": [], "explanation": "why not"}.
- Prefer the safest command that does what was asked. Never delete or change data unless the person clearly asked for it.
"""

EXAMPLES_SQL = """\
Examples (schema: students(id INT, name TEXT, marks INT)):
Q: show everyone who scored above 80
A: {"commands": ["select * from students where marks > 80"], "explanation": "Lists students with marks over 80."}
Q: ethana per marks 50 ku keela irukku?   (how many have marks below 50)
A: {"commands": ["select count(*) as total from students where marks < 50"], "explanation": "Counts students with marks below 50."}
"""

EXAMPLES_NOSQL = """\
Examples (collection: students with fields id, name, marks):
Q: show everyone who scored above 80
A: {"commands": ["select * from students where marks > 80"], "explanation": "Lists students with marks over 80."}
"""

DESIGN_RULES = """\
The person describes an app or data they want to store. Design the tables.
- Reply with ONE JSON object: {"commands": ["make ...", "make ...", "index ..."], "explanation": "short plan, mention how tables link"}
- Every table gets an `id INT PRIMARY KEY AUTO_INCREMENT` column. Link tables with a column named like `student_id` (there are no foreign keys).
- Use only INT, FLOAT, TEXT, TIMESTAMP. Add NOT NULL / UNIQUE / DEFAULT where sensible. Add `index` commands for columns used to look things up.
- Use only `make` and `index` commands. Do not create tables that already exist.
- Indexes are SEPARATE commands after the tables, never inside make(...). Syntax: index table_name (column_name)   (ONE column per index command; for two columns write two commands)
Example:
{"commands": ["make students (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL)", "make marks (id INT PRIMARY KEY AUTO_INCREMENT, student_id INT, score INT)", "index marks (student_id)"], "explanation": "Marks link to students by student_id."}
"""

FIX_RULES = """\
A command failed. Explain the mistake in one or two plain sentences, then give the corrected command.
Reply with ONE JSON object: {"commands": ["corrected command"], "explanation": "what was wrong"}
If it cannot be fixed, use {"commands": [], "explanation": "..."}.
"""


def describe_schema(session):
    """Names, types and rules only. No row data."""
    db = session.db or {}
    if not db:
        return "(no tables yet)"
    lines = []
    for name, table in db.items():
        if session.mode == "sql":
            cols = ", ".join(f"{c} {table['types'].get(c, '')}".strip() for c in table["columns"])
            rules = table.get("rules") or {}
            extra = []
            if rules.get("primary_key"):
                extra.append(f"primary key {rules['primary_key']}")
            if rules.get("unique"):
                extra.append("unique " + ",".join(rules["unique"]))
            if rules.get("not_null"):
                extra.append("not null " + ",".join(rules["not_null"]))
            lines.append(f"{name}({cols})" + (f"  [{'; '.join(extra)}]" if extra else ""))
        else:
            fields = []
            for rec in table:
                for k in rec:
                    if k not in fields:
                        fields.append(k)
            lines.append(f"{name}: fields {', '.join(fields) if fields else '(none yet)'}")
    return "\n".join(lines)


def system_prompt(session, task="ask", failure=None):
    grammar = SQL_GRAMMAR if session.mode == "sql" else NOSQL_GRAMMAR
    schema = describe_schema(session)
    if task == "design":
        head = grammar + DESIGN_RULES
    elif task == "fix":
        head = grammar + FIX_RULES
    else:
        head = grammar + RULES + (EXAMPLES_SQL if session.mode == "sql" else EXAMPLES_NOSQL)
    return f"{head}\nCurrent schema:\n{schema}\n"
