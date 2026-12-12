"""'buildapp NAME: describe your app': the AI designs the tables, we make the database, a project key and a working starter web page.

Who does what:
  * The AI only proposes `make` / `index` commands (checked by the same parser and rules as 'design'). It never writes the web page.
  * The page is a fixed, reviewed template that reads your tables at run time (list, search, add, edit, delete). Nothing the AI says is put into
    page code: titles and texts go into config.js as JSON data and are shown as plain text.
  * Nothing is created until you confirm. If anything fails, the new database is removed again.
  * Files go to  Downloads/apps/NAME/  (index.html, config.js, README.txt). While you run the server locally the app opens at /apps/YOU/NAME/.
"""
import json
import os
import re
import shutil

from ..core import permissions
from ..core.session import Session
from ..errors import XdbError
from ..parsing import parse_script
from .assistant import ALLOWED_DESIGN, MAX_QUESTION, Assistant

NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{2,30}$")
MAX_TABLES = 8
MAX_COLUMNS = 20
TEMPLATE = os.path.join(os.path.dirname(__file__), "app_template.html")
USAGE = "Usage: buildapp NAME: describe the app   e.g.  buildapp library: books, members and who borrowed which book"


def clean_name(name):
    name = (name or "").strip().lower().replace(" ", "-")
    if not NAME_RE.match(name):
        raise XdbError("App names use 3-31 lowercase letters, digits, - or _, starting with a letter (e.g. library).")
    return name


def db_name_for(app):
    return app.replace("-", "_")


def title_for(app):
    return app.replace("-", " ").replace("_", " ").title()


def check_plan(plan, role=None):
    """Re-check a plan (even one we made ourselves, since it may have travelled through a browser). -> cleaned plan."""
    if not isinstance(plan, dict):
        raise XdbError("The plan is not valid.")
    name = clean_name(plan.get("name"))
    commands = plan.get("commands")
    if not isinstance(commands, list) or not commands or not all(isinstance(c, str) for c in commands) or len(commands) > 20:
        raise XdbError("The plan needs 1 to 20 commands.")
    made, tables = set(), []
    for text in commands:
        try:
            parsed = parse_script(text, "sql")
        except XdbError as e:
            raise XdbError(f"'{text}' is not valid: {e}")
        if len(parsed) != 1 or parsed[0].kind not in ALLOWED_DESIGN:
            raise XdbError("The plan may only contain make and index commands, one per item.")
        cmd = parsed[0]
        permissions.check(role, cmd.kind)
        if cmd.kind == "make":
            if cmd["table"] in made:
                raise XdbError(f"Table '{cmd['table']}' is listed twice.")
            if len(cmd["columns"]) > MAX_COLUMNS:
                raise XdbError(f"Table '{cmd['table']}' has too many columns (limit {MAX_COLUMNS}).")
            made.add(cmd["table"])
            tables.append({"name": cmd["table"], "columns": [{"name": c, "type": t} for c, t in cmd["columns"]],
                           "primary_key": cmd["rules"]["primary_key"]})
        elif cmd["table"] not in made:
            raise XdbError(f"Index command for '{cmd['table']}' comes before its table is made.")
    if not tables:
        raise XdbError("The plan makes no tables.")
    if len(tables) > MAX_TABLES:
        raise XdbError(f"Too many tables (limit {MAX_TABLES} for a starter app).")
    tagline = " ".join(str(plan.get("explanation") or plan.get("tagline") or "").split())[:200]
    return {"name": name, "title": title_for(name), "db": db_name_for(name), "tagline": tagline,
            "commands": [c.strip().rstrip(";") for c in commands], "tables": tables}


def propose(assistant, name, description):
    """Ask the AI for the tables. -> plan dict, or a message string when the AI could not."""
    s = assistant.s
    if s.mode != "sql":
        return "App Builder works in SQL mode (switch to SQL)."
    permissions.check(s.role, "make")
    name = clean_name(name)
    description = " ".join((description or "").split())
    if len(description) < 5:
        return USAGE
    if len(description) > MAX_QUESTION:
        return f"That description is too long (limit {MAX_QUESTION} characters)."
    scratch = Session("sql", role=s.role)
    scratch.db = {}                                    # a clean slate: the app gets its own new database
    scratch.ai_provider = s.ai_provider
    helper = Assistant(scratch)
    helper.max_commands = 16
    ask = description + f"\n(Keep it small: at most {MAX_TABLES - 2} tables, and only a few `index` commands for link columns like student_id.)"
    got = helper._generate("design", ask, ALLOWED_DESIGN)
    if isinstance(got, str):
        return got
    _, texts, _, explanation = got
    plan = check_plan({"name": name, "commands": texts, "explanation": explanation}, s.role)
    return plan


def plan_text(plan):
    lines = [f"App '{plan['title']}'  (database: {plan['db']})"]
    if plan["tagline"]:
        lines.append(f"Plan: {plan['tagline']}")
    lines.append("Tables:")
    for t in plan["tables"]:
        lines.append(f"  {t['name']}: " + ", ".join(f"{c['name']} {c['type']}" for c in t["columns"]) +
                     ("" if t["primary_key"] else "   (no primary key: this table will be view-and-add only)"))
    lines.append("Will create: the database, these tables, a write key for the app, and a web page folder.")
    return "\n".join(lines)


def app_folder(session, name):
    return os.path.join(session.files_dir(), "apps", name)


def write_files(folder, plan, key, url=""):
    os.makedirs(folder, exist_ok=True)
    cfg = {"url": url, "key": key or "", "database": plan["db"], "title": plan["title"], "tagline": plan["tagline"]}
    with open(os.path.join(folder, "config.js"), "w", encoding="utf-8") as f:
        f.write("// Settings for this app. url: leave empty when the app is opened from the Own_LocalDB server;\n"
                "// when you host these files elsewhere, put your API address here, e.g. \"https://api.mysite.com\".\n"
                "// key: a project key. Anyone who can open the page can read it, so for a public website use a READ key.\n"
                "window.XDB_APP = " + json.dumps(cfg, indent=2, ensure_ascii=False).replace("</", "<\\/") + ";\n")
    shutil.copyfile(TEMPLATE, os.path.join(folder, "index.html"))
    with open(os.path.join(folder, "README.txt"), "w", encoding="utf-8") as f:
        f.write(f"{plan['title']} - made with Own_LocalDB App Builder\n\n"
                f"Open it while your server runs:  /apps/<your user>/{plan['name']}/\n"
                "It is plain HTML + JavaScript: no install, no build. Edit index.html freely.\n\n"
                "Going live: run  python -m xdb.deploy bundle YOUR_USER --db " + plan["db"] + " --domain api.yoursite.com --origins https://yoursite.com\n"
                "then upload this folder to any static host (Netlify, GitHub Pages...) and set url in config.js to your API address.\n"
                "The key in config.js can be read by every visitor: for a public site, create a READ key instead\n"
                "(python -m xdb.admin new-key) or put a login in front of the page.\n")


def create(session, plan, make_key=None):
    """Make the database, tables, key and files. -> dict. Undoes the database if anything fails."""
    plan = check_plan(plan, session.role)
    permissions.check(session.role, "make")
    probe = Session("sql", data_dir=session.data_dir, role=session.role, username=session.username, files_dir=session._files_dir)
    if os.path.exists(probe.db_file(plan["db"])):
        raise XdbError(f"A database named '{plan['db']}' already exists. Pick another app name.")
    folder = app_folder(session, plan["name"])
    if os.path.exists(folder):
        raise XdbError(f"The folder {folder} already exists. Pick another app name or remove it.")
    made_db = False
    try:
        probe._run(parse_script(f"create database {plan['db']}", "sql")[0])
        made_db = True
        probe._run(parse_script(f"use {plan['db']}", "sql")[0])
        for text in plan["commands"]:
            probe._run(parse_script(text, "sql")[0])
        key = make_key(plan["db"]) if make_key else None
        write_files(folder, plan, key)
    except Exception:
        if made_db:
            try:
                probe._run(parse_script(f"remove {plan['db']}", "sql")[0])
            except Exception:
                pass
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"database": plan["db"], "folder": folder, "key": key, "tables": [t["name"] for t in plan["tables"]],
            "path": f"/apps/{session.username}/{plan['name']}/" if session.username else None}


# ---- console ---------------------------------------------------------------------------------------------------------
def run_command(assistant, rest):
    s = assistant.s
    name, sep, description = rest.partition(":")
    if not sep or not name.strip():
        return USAGE
    plan = propose(assistant, name, description)
    if isinstance(plan, str):
        return plan

    def apply():
        res = create(s, plan, make_key=_key_maker(s))
        lines = [f"Created database '{res['database']}' with tables {', '.join(res['tables'])}.",
                 f"App files: {res['folder']}"]
        if res["path"]:
            lines.append(f"Open it (while the server runs):  http://127.0.0.1:8000{res['path']}")
        lines.append("A project key was written into config.js." if res["key"] else
                     "No project key was made (log in through the web app to get one). Create one with: python -m xdb.admin new-key")
        return "\n".join(lines)

    assistant.pending = {"apply": apply}
    return plan_text(plan) + "\nCreate it? Type yes or no."


def _key_maker(session):
    """A function that makes a write key for the new database, or None when this session has no account."""
    if not session.username:
        return None

    def make(database):
        from ..server import apikeys, models
        models.init_db()
        db = models.SessionLocal()
        try:
            _, key = apikeys.create_key(db, session.username, f"app {database}", database, "write")
            return key
        except Exception:
            return None                                     # no account in users.db: the app still gets made, without a key
        finally:
            db.close()
    return make
