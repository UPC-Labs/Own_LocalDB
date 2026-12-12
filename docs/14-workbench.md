# 14 - The Workbench (the web app): ER diagram, designer, query editor, SQL export, data editor

*Modules M7 (web app) and M15 (workbench redesign).*

**In plain words:** the web app at **http://127.0.0.1:8000/ui** works like a database workbench: a navigator on the left, tabs in the middle, the AI on the right.

**Setup:** [00-install.md](00-install.md). The page is `static/ui.html` with `static/app.css` and `static/js/*.js`: keep the whole `static` folder together.

## The screen

| Area | What it does |
|---|---|
| **Top bar** | current database, SQL/NoSQL switch, **Ctrl+K** search for tables and actions, **Ask AI**, light/dark, your account menu |
| **Left rail** | Overview, ER diagram, Query editor, Design a table, Export SQL, then the AI tools (Smart import, AI column, App Builder), Project keys, API docs |
| **Navigator** | databases and tables (with columns and indexes). Right-click a table: open, structure, query, show in ER diagram, copy name, drop. **+** creates a database. |
| **Tabs** | tables, queries, the diagram, the designer and the export stay open side by side |
| **AI panel** | **Chat** (memory and charts, [12](12-chat-memory-charts.md)) and **Do** (design, ask, check, fix; always waits for your Yes, [04](04-ai-assistant.md)) |
| **Output** (bottom, status bar) | the old console: type any command, answer AI questions with yes/no |

## The five workbench features

1. **Data editor.** Open a table: double-click a cell to edit it (Enter saves, Esc cancels), **Add row**, trash icon to delete a row, click a header to sort, type `age > 18` in the filter, change rows per page. The **Structure** sub-tab lists columns and rules, links, indexes (add one) and a **Drop table** button. Tables without a primary key are read-only.
2. **ER diagram (reverse engineering).** Every table as a box with PK/FK marks, types and row counts; dashed links start at the linking column. Drag boxes (your layout is remembered in this browser), zoom, **Fit**, **Names only**, click a table to highlight its links, double-click to open it. **Export** gives **PNG**, **SVG**, **Mermaid** text (paste into GitHub or Notion) and xdb schema commands. xdb has no foreign keys, so links are **guesses** from names like `student_id` -> `students.id`.
3. **Table designer (forward engineering).** Name the table, add columns with type, key, auto number, required, unique and default; start from a template (People, Products, Notes); the exact `make ...` command is shown live and runs when you press **Create table**.
4. **Query editor.** Write any command, **Ctrl+Enter** runs, **Explain**, **History** (last 30, kept in this browser), table chips, results as a grid. **Write it with AI** opens the AI panel.
5. **Export SQL.** `CREATE TABLE` and `CREATE INDEX` for **PostgreSQL, MySQL or SQLite** (optionally with guessed foreign keys), **Copy** or **Download**, or **Export with data** into your Downloads folder in any format ([02](02-import-export.md)).

API: `GET /api/db/{db}/diagram` returns `{mode, tables, relations, mermaid, schema}`; `GET /api/db/{db}/ddl?dialect=postgres|mysql|sqlite&foreign_keys=true|false` returns `{sql}` (SQL databases only). A read-only project key can use both.

## Test it

```powershell
python -m pytest tests/server/test_diagram.py tests/server/test_ddl.py -q
```

Expected: **14 passed**. They check the diagram data, that the generated SQLite text really runs in SQLite, that no server or AI text is ever put on the page as HTML, and that every script the page loads exists.

Manual (5 minutes), after `create database library` and these commands in the **Output** panel:
```
make members (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, email TEXT UNIQUE)
make books (id INT PRIMARY KEY AUTO_INCREMENT, title TEXT)
make borrows (id INT PRIMARY KEY AUTO_INCREMENT, member_id INT, book_id INT)
```
1. Press **ER diagram**. Expected: three boxes and two dashed links from `borrows`.
2. Drag `borrows` somewhere else, press **Export -> Download PNG**. Expected: a PNG downloads.
3. Open `members`, **Add row** with a name, double-click the name, change it, press Enter. Expected: a green flash, and a reload shows the change.
4. **Export SQL**, choose **MySQL**, tick **Add guessed foreign keys**. Expected: `CREATE TABLE` text with backticks and two `FOREIGN KEY` lines.
5. Press **Ctrl+K**, type `design`, Enter. Expected: the table designer opens.

## Limits

Links are guesses. The browser remembers diagram layout per database in this browser only. Very wide tables are shown in full.
