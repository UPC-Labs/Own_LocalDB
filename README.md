# Own_LocalDB (xdb)

**Your own database, on your own computer.** Write SQL or MongoDB-style commands (even in Tanglish), browse your data in a modern web workbench, connect your React/Flutter app, and ask an AI that runs **locally** (Ollama, free, nothing leaves your laptop) to design, query, clean and explain your data.

Python 3.11+ | works on a normal CPU laptop | no paid AI needed | 657 automated tests

---

## 1. Install in one line (Windows)

Open **PowerShell** (not as administrator) and run:

```powershell
irm https://raw.githubusercontent.com/YOUR_GITHUB_USER/Own_LocalDB/main/install.ps1 | iex
```

> Replace `YOUR_GITHUB_USER` with the GitHub account that hosts this project (the repository must be **public** for `irm` to download it). No GitHub? Use the zip: `.\install.ps1 -FromZip C:\path\Own_LocalDB.zip`. See [docs/00-install.md](docs/00-install.md).

It installs, in order: **Python 3.12** (only if missing) -> the project into `%USERPROFILE%\Own_LocalDB` -> a private `.venv` with the packages -> **Ollama** -> the AI models `llama3.2:3b` and `nomic-embed-text` -> a **Desktop shortcut**. Safe to run again: it updates the code and keeps your data.

Start it any time with the Desktop shortcut **Own_LocalDB**, or:

```powershell
cd $HOME\Own_LocalDB
.\start.cmd
```

Then open **http://127.0.0.1:8000/ui**. Linux and macOS: manual steps in [docs/00-install.md](docs/00-install.md).

## 2. Run it by hand

```powershell
pip install -r requirements.txt
python main.py
```

Two things start together: the web server (web app at `/ui`, API docs at `/docs`, health check at `/health`) and the **console** (log in or register, pick SQL or NoSQL, type commands). Close with `exit`.

## 3. Test it

```powershell
python -m pytest -q
```

Expected: **657 passed** (a test or two may be skipped depending on your computer). Each feature has its own smaller test command in its guide below.

---

## 4. Features (one guide each)

Every guide has: what it is in plain words, install/setup, how to run it, how to test it (automatic and by hand), and limits.

| # | Guide | What you get | Tests |
|---|---|---|---|
| 0 | [Install and run](docs/00-install.md) | One-line installer, manual install, env variables, data folders, troubleshooting, uninstall | - |
| 1 | [Core database](docs/01-core-database.md) | SQL and NoSQL modes, queries, JOIN, GROUP BY, rules, indexes, transactions, crash-safe files, Tanglish | 194 |
| 2 | [Import and export](docs/02-import-export.md) | CSV, JSON, SQL <-> MySQL, PostgreSQL, SQLite, MongoDB; export to XML | 52 |
| 3 | [Accounts and security](docs/03-accounts-security.md) | Users, roles, private data per user, tokens, rate limits | 66 |
| 4 | [AI assistant](docs/04-ai-assistant.md) | Ask in plain English, design schemas, fix errors (Ollama) | 80 |
| 5 | [REST API](docs/05-rest-api.md) | Every feature over HTTP with docs at `/docs` | 49 |
| 6 | [Connect your app](docs/06-connect-your-app.md) | Project keys, JavaScript and Dart clients, React demo | 18 |
| 7 | [AI search, chat, data check](docs/07-ai-search-chat-check.md) | Search by meaning, chat with data, find odd values | 40 |
| 8 | [MCP server](docs/08-mcp-server.md) | Let Claude Desktop use one database safely | 25 |
| 9 | [Go live](docs/09-go-live.md) | Deploy bundle, Docker, HTTPS, backups | 19 |
| 10 | [Smart Import and Clean](docs/10-smart-import.md) | Messy file -> clean table, with a preview | 22 |
| 11 | [AI columns](docs/11-ai-columns.md) | A new column the AI fills row by row | 35 |
| 12 | [Chat with memory and charts](docs/12-chat-memory-charts.md) | Follow-up questions, bar/line/pie charts | 19 |
| 13 | [App Builder](docs/13-app-builder.md) | One sentence -> database + working web page | 24 |
| 14 | [Workbench](docs/14-workbench.md) | Navigator, data editor, ER diagram, table designer, query editor, SQL export | 14 |

(The 657 total also includes shared tests that belong to no single guide.)

## 5. A 2-minute taste

In the console (or the **Output** panel of the web app):

```
create database shop;  use shop;
make customers (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, city TEXT);
include customers (name, city) values ('Asha', 'Chennai'), ('Ravi', 'Madurai');
select city, count(*) as n from customers group by city;
ask how many customers per city?          -- AI, needs Ollama
```

Or Tanglish: `sei customers (...)`, `serthu customers (...)`, `kaattu * ingirunthu customers`. See [docs/01-core-database.md](docs/01-core-database.md).

## 6. How it fits together

```
 your app / browser / Claude Desktop / console
          |
   FastAPI server  (login, roles, project keys, rate limits)   <- xdb/server
          |
   command layer (parse -> run)  <- xdb/parsing + xdb/engines (sql, nosql)
          |
   JSON database files, written atomically   <- xdb/core/storage.py
          |
   data/<user>/<db>.json
   AI features: xdb/ai  -> Ollama on your computer (schema only unless you allow data)
```

## 7. Project structure

```
Own_LocalDB/
|-- main.py               server + console together
|-- mcp_server.py         MCP server for Claude Desktop
|-- install.ps1           one-line Windows installer (irm | iex)
|-- start.cmd, start.ps1  start the app (Desktop shortcut uses these)
|-- requirements.txt
|-- docs/                 one guide per feature (00-install ... 14-workbench)
|-- static/               web workbench: ui.html, app.css, js/{core,views,diagram,ai,main}.js
|-- clients/              JavaScript and Dart client libraries + demo apps
|-- xdb/
|   |-- parsing/          text -> commands (English + Tanglish)
|   |-- engines/          commands -> results (sql, nosql, rules, indexes)
|   |-- core/             sessions, storage, permissions
|   |-- exporters/ importers/   files <-> database
|   |-- ai/               assistant, semantic search, smart import, AI columns, chat, app builder
|   |-- server/           FastAPI app, routes, data API, security
|   |-- mcp/              MCP server
|   |-- cli/              login menu and console
|   |-- diagram.py        ER diagram data and SQL (DDL) export
|   |-- deploy.py         go-live bundle and backups
|   `-- admin.py          user and key admin tool
|-- tests/                mirrors xdb/ (657 tests)
`-- Downloads/            exported files land here (per user)
```

## 8. Settings that matter (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `XDB_HOME` | project folder | where data, users and the secret live |
| `XDB_PORT` / `PORT`, `XDB_HOST` | 8000, 127.0.0.1 | where the server listens |
| `XDB_AI_PROVIDER`, `XDB_AI_MODEL` | ollama, llama3.2:3b | the AI backend |
| `XDB_OLLAMA_URL` | http://localhost:11434 | where Ollama runs |
| `XDB_AI_SHARE_DATA` | no | `yes` lets a non-local AI see row values |
| `XDB_ENV`, `XDB_CORS_ORIGINS`, `XDB_ALLOW_REGISTER`, `XDB_SECRET_KEY` | | production switches ([go live](docs/09-go-live.md)) |

Full list: [docs/00-install.md](docs/00-install.md).

## 9. Safety and privacy

* The AI sees your **schema only**, never your rows, unless it runs on your own computer (Ollama) or you set `XDB_AI_SHARE_DATA=yes`.
* AI text is never executed on its own: you see the command and answer yes/no. In the web app it is shown as plain text, never as HTML.
* Passwords and project keys are stored only as hashes. Secrets are never printed.
* Data files are written to a temp file and swapped in, so a crash cannot half-write a database.
* Each user's data is private. Project keys are limited to one database and can be read-only.
* Never share `users.db`, `.xdb_secret` or the `data` folder.

## 10. Honest limits

Data is stored as JSON files and served by one process: great for prototypes, learning, college projects and small sites; not for millions of rows or many writers. Not yet supported: arithmetic in queries, subqueries, RIGHT/FULL JOIN, reading rules from imported SQL files. The 3B local model is helpful but not perfect: always read before you press yes. The installer and the Dart client have not been run on every setup; report problems.

## 11. Roadmap (all done)

M1 foundation - M2 import/export - M3 query power - M4 storage safety - M5 security and users - M6 AI helper - M7 REST API and web app - M7b/c client libraries and project keys - M8 semantic search, chat, data checks - M9 MCP server - M10 go live - M11 Smart Import - M12 AI columns - M13 chat memory and charts - M14 App Builder - M15 Workbench - README, per-feature guides and one-line installer.
