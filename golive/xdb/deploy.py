"""Go live.   python -m xdb.deploy <command>

    bundle USER [--db NAME ...] [--out golive] [--domain api.example.com] [--origins https://myapp.com]
                [--no-keys] [--with-exports] [--force]
        Builds a folder you can put on a server: the server code, your databases, your account and
        (optionally) your project keys, a Dockerfile, docker-compose.yml, an .env with a fresh secret, and a step by step guide.
        Your app keeps working with the SAME keys: only its server address changes.

    backup OUT.zip
        Safe copy of all databases and accounts (run it on the server, or locally).

Honest limits: databases are JSON files read by ONE server process. That is fine for a prototype, a college project or a small site.
For heavy traffic or several servers, move the data to PostgreSQL / MySQL / MongoDB with the export files (--with-exports).
"""
import argparse
import os
import secrets
import shutil
import sqlite3
import sys
import zipfile
from datetime import datetime

from . import paths
from .constants import DB_RE
from .core import storage
from .core.session import Session
from .errors import XdbError

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(PACKAGE_DIR)
SERVER_REQUIREMENTS = "fastapi\nuvicorn\nsqlalchemy\nbcrypt\nPyJWT\nrequests\npydantic\n"

DOCKERFILE = '''FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \\
    XDB_HOME=/var/lib/xdb XDB_HOST=0.0.0.0 XDB_ENV=production XDB_ALLOW_REGISTER=false
WORKDIR /app
COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY xdb ./xdb
COPY static ./static
# Your starting data. It is copied into the volume ONLY the first time the container starts.
COPY state /seed
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh && mkdir -p /var/lib/xdb
VOLUME /var/lib/xdb
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/health')" || exit 1
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-m", "xdb.server"]
'''

ENTRYPOINT = '''#!/bin/sh
set -e
# First start: copy the bundled data into the (empty) volume. Later starts keep whatever is in the volume.
if [ ! -f "$XDB_HOME/users.db" ]; then
  echo "[xdb] first start: copying bundled data into $XDB_HOME"
  cp -a /seed/. "$XDB_HOME"/
fi
exec "$@"
'''

COMPOSE_PLAIN = '''services:
  xdb:
    build: .
    restart: unless-stopped
    env_file: .env
    ports:
      - "8000:8000"          # plain http. Add a domain (see README-DEPLOY.md) to get https.
    volumes:
      - xdb_state:/var/lib/xdb
volumes:
  xdb_state: {}
'''

COMPOSE_HTTPS = '''services:
  xdb:
    build: .
    restart: unless-stopped
    env_file: .env
    environment:
      XDB_FORWARDED_IPS: "*"
    expose:
      - "8000"               # not published: only Caddy (below) can reach it
    volumes:
      - xdb_state:/var/lib/xdb
  caddy:
    image: caddy:2
    restart: unless-stopped
    env_file: .env
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
    depends_on:
      - xdb
volumes:
  xdb_state: {}
  caddy_data: {}
'''

CADDYFILE = '''# Caddy gets a free https certificate for your domain automatically.
{$XDB_DOMAIN} {
    reverse_proxy xdb:8000
}
'''

GITIGNORE = ".env\n__pycache__/\n*.pyc\n"
DOCKERIGNORE = ".env\n__pycache__/\n*.pyc\nexports/\n"


# ---- helpers ------------------------------------------------------------------------------------------------
def _fail(message):
    raise XdbError(message)


def user_databases(username):
    """{name: path} of the user's database files."""
    folder = os.path.join(paths.data_root(), username.lower())
    found = {}
    if os.path.isdir(folder):
        for fname in sorted(os.listdir(folder)):
            if fname.endswith(".json") and DB_RE.match(fname[:-5]):
                found[fname[:-5]] = os.path.join(folder, fname)
    return found


def _copy_package(out):
    shutil.copytree(PACKAGE_DIR, os.path.join(out, "xdb"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.tmp"))
    static_src = os.path.join(PROJECT_DIR, "static")
    static_dst = os.path.join(out, "static")
    if os.path.isdir(static_src):
        shutil.copytree(static_src, static_dst, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        os.makedirs(static_dst)
    if not os.path.exists(os.path.join(static_dst, "ui.html")):
        _fail("static/ui.html is missing, so the web app would not work. Run this from your Own_LocalDB project folder.")


def _write(path, text, mode=None):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if mode is not None:
        try:
            os.chmod(path, mode)
        except OSError:
            pass


def _copy_account(out_state, username, with_keys, included):
    """Put ONLY this user (with their password hash) and their active keys for the included databases into a new users.db."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from .server import models, users
    src = models.SessionLocal()
    try:
        models.init_db()
        user = users.find_user(src, username)
        if not user:
            _fail(f"There is no account '{username}'. Check the name with:  python -m xdb.admin list")
        eng = create_engine(f"sqlite:///{os.path.join(out_state, 'users.db')}")
        models.Base.metadata.create_all(eng)
        dst = sessionmaker(bind=eng)()
        try:
            dst.add(models.User(username=user.username, password=user.password, role="admin"))   # owner of this server
            copied = []
            if with_keys:
                rows = src.query(models.ApiKey).filter(models.ApiKey.username == user.username,
                                                      models.ApiKey.revoked == False).all()  # noqa: E712
                for k in rows:
                    if k.database in included:
                        dst.add(models.ApiKey(username=user.username, name=k.name, database=k.database, access=k.access,
                                              prefix=k.prefix, key_hash=k.key_hash, revoked=False, created=k.created))
                        copied.append((k.name, k.database, k.access))
            dst.commit()
        finally:
            dst.close()
            eng.dispose()
        return user.username, copied
    finally:
        src.close()


def _exports(username, names, out):
    """Migration files for real databases (Postgres, MySQL, SQLite, MongoDB, CSV/JSON) next to the bundle."""
    made = []
    base = os.path.join(out, "exports")
    for name in names:
        try:
            kind = storage.detect_type(storage.load(user_databases(username)[name]))
        except XdbError:
            continue
        if kind not in ("sql", "nosql"):
            continue
        folder = os.path.join(base, name)
        s = Session(kind, data_dir=os.path.join(paths.data_root(), username.lower()), files_dir=folder)
        s.execute(f"use {name}")
        plan = ([("postgres", "POSTGRES"), ("mysql", "MYSQL"), ("sqlite", "SQLITE"), ("csv", "CSV")] if kind == "sql"
                else [("mongo", "MONGO"), ("json", "JSON")])
        for label, fmt in plan:
            result = s.execute(f"export {name} as {name}_{label} in {fmt}")
            made.append((name, label, result.splitlines()[0] if result else ""))
    return made


def _search_index_warnings(username, names):
    warns = []
    folder = os.path.join(paths.data_root(), username.lower())
    import json
    for name in names:
        side = os.path.join(folder, name + ".vectors")
        if os.path.exists(side):
            try:
                with open(side, encoding="utf-8") as f:
                    models_used = {v.get("model", "") for v in json.load(f).get("indexes", {}).values()}
            except (ValueError, OSError):
                continue
            if any(m.startswith("ollama:") for m in models_used):
                warns.append(f"Database '{name}': its search index was built with Ollama. The server needs Ollama too "
                             f"(and 'ollama pull nomic-embed-text'), or rebuild it with XDB_EMBED_PROVIDER=builtin.")
    return warns


GUIDE = '''# Going live with {title}

This folder is a complete copy of the server: its code, your database(s), your account and your project keys.
{summary}

## 0. What you need
* A computer that is always on and reachable from the internet: a cheap VPS (any provider), or a hosting service that runs Docker.
* Docker (https://docs.docker.com/engine/install/). Nothing else: Python is inside the container.
* (Recommended) a domain name pointing to the server, so you get https.

## 1. Look at `.env`
* `XDB_SECRET_KEY` was generated for you. It signs login tokens. Keep `.env` private: never commit it, never share it.
* `XDB_CORS_ORIGINS` = the web address(es) of YOUR website, e.g. `https://myapp.com`. Only those sites may call the API from a browser.{origins_note}
* `XDB_ALLOW_REGISTER=false`: strangers cannot sign up. Add accounts yourself (step 4).

## 2. Start it
{start}

Check:  `curl {health_url}`   ->   {{"status":"ok"}}

## 3. Point your app at the server
Same keys, new address. In your React app's `.env.production`:

    VITE_XDB_URL={public_url}
    VITE_XDB_KEY=<the same project key you used locally>
    VITE_XDB_DB=<database name>

Flutter: `XdbClient(url: '{public_url}', apiKey: '...', database: '...')`.
Then build and host your frontend (Netlify, Vercel, GitHub Pages, Firebase Hosting ...: `npm run build` and upload `dist/`).
{keys_note}

## 4. Everyday commands (run in this folder on the server)
    docker compose logs -f xdb                              # watch it run
    docker compose exec xdb python -m xdb.admin add-user NEWNAME     # create another account
    docker compose exec xdb python -m xdb.admin new-key {owner} DATABASE read "my website"   # make a key
    docker compose exec xdb python -m xdb.admin keys {owner}
    docker compose exec xdb python -m xdb.admin revoke-key {owner} 1
    docker compose up -d --build                            # after you change anything here

Log in at `{public_url}/ui` with your usual username and password to browse data and use the console.

## 5. Back up (do this regularly!)
    docker compose exec xdb python -m xdb.deploy backup /var/lib/xdb/backups/backup.zip
    docker compose cp xdb:/var/lib/xdb/backups ./backups
Copy `backups` somewhere else (your own computer, cloud storage). A server disk can fail.

## 6. Security checklist
* [ ] Use https (set a domain). With plain http, passwords and keys travel readable.
* [ ] `.env` is private and not in git.
* [ ] Put keys that sit inside a public website's code on **read** access only: anyone can read them in the browser.
      For writing data from a website, send it through your own backend that holds a write key.
* [ ] Keep `XDB_ALLOW_REGISTER=false`.
* [ ] Back up. Test restoring once.

## 7. Using a hosting service instead of your own server (Render, Railway, Fly.io ...)
Push this folder to a PRIVATE git repository (it contains account and key hashes), create a "web service" from the Dockerfile,
add a persistent disk mounted at `/var/lib/xdb`, and copy the lines of `.env` into the service's environment settings.
The service gives you the https address; use it as `XDB_CORS_ORIGINS` partner and as your app's URL.

## 8. Limits (honest)
Data is stored in JSON files and handled by one process: good for prototypes, college projects and small sites
(hundreds of users, thousands of rows). If you outgrow it, `exports/` (made with `--with-exports`) holds files to import into
PostgreSQL, MySQL, SQLite or MongoDB, and your app can then switch to that database.
{warnings}
'''


def build_bundle(username, names=None, out="golive", domain=None, origins=None, with_keys=True, with_exports=False, force=False):
    """Creates the folder. Returns a dict describing what was put in it. A failed build leaves no half-made folder."""
    created = []
    try:
        return _build(username, names, out, domain, origins, with_keys, with_exports, force, created)
    except BaseException:
        for path in created:
            shutil.rmtree(path, ignore_errors=True)
        raise


def _build(username, names, out, domain, origins, with_keys, with_exports, force, created):
    out = os.path.abspath(out)
    owner = username
    from .server import models, users
    models.init_db()
    check = models.SessionLocal()
    try:
        if not users.find_user(check, username):
            _fail(f"There is no account '{username}'. Check the name with:  python -m xdb.admin list")
    finally:
        check.close()
    available = user_databases(owner)
    if not available:
        _fail(f"'{username}' has no databases in {os.path.join(paths.data_root(), username.lower())}.")
    chosen = list(names) if names else list(available)
    for n in chosen:
        if n not in available:
            _fail(f"Database '{n}' was not found for '{username}'. Available: {', '.join(available)}")
        storage.load(available[n])                      # refuses a damaged file instead of shipping it
    if domain:
        domain = domain.strip().lower()
        if not domain or not all(c.isalnum() or c in ".-" for c in domain):
            _fail("The domain should look like api.example.com (no https:// and no slashes).")
    if os.path.exists(out) and os.listdir(out):
        if not force:
            _fail(f"'{out}' already exists and is not empty. Choose another --out folder, or add --force to replace it.")
        shutil.rmtree(out)
    os.makedirs(out, exist_ok=True)
    created.append(out)

    _copy_package(out)
    state = os.path.join(out, "state")
    os.makedirs(os.path.join(state, "data", owner.lower()))
    for n in chosen:
        shutil.copy2(available[n], os.path.join(state, "data", owner.lower(), n + ".json"))
        side = os.path.join(os.path.dirname(available[n]), n + ".vectors")
        if os.path.exists(side):
            shutil.copy2(side, os.path.join(state, "data", owner.lower(), n + ".vectors"))
    account, copied_keys = _copy_account(state, owner, with_keys, set(chosen))

    secret = secrets.token_hex(32)
    origin_list = [o.strip().rstrip("/") for o in (origins or "").split(",") if o.strip()]
    env = ["# Generated by: python -m xdb.deploy bundle. KEEP THIS FILE PRIVATE.",
           f"XDB_SECRET_KEY={secret}",
           f"XDB_CORS_ORIGINS={','.join(origin_list)}",
           "XDB_ALLOW_REGISTER=false", "XDB_ENV=production", "XDB_TOKEN_MINUTES=60"]
    if domain:
        env.append(f"XDB_DOMAIN={domain}")
    env += ["", "# Optional AI (the ask / chat commands). Remove the # and fill in ONE of these:",
            "# ANTHROPIC_API_KEY=", "# XDB_AI_PROVIDER=ollama", "# XDB_OLLAMA_URL=http://host.docker.internal:11434"]
    _write(os.path.join(out, ".env"), "\n".join(env) + "\n", 0o600)
    _write(os.path.join(out, "requirements-server.txt"), SERVER_REQUIREMENTS)
    _write(os.path.join(out, "Dockerfile"), DOCKERFILE)
    _write(os.path.join(out, "docker-entrypoint.sh"), ENTRYPOINT, 0o755)
    _write(os.path.join(out, "docker-compose.yml"), COMPOSE_HTTPS if domain else COMPOSE_PLAIN)
    if domain:
        _write(os.path.join(out, "Caddyfile"), CADDYFILE)
    _write(os.path.join(out, ".gitignore"), GITIGNORE)
    _write(os.path.join(out, ".dockerignore"), DOCKERIGNORE)

    exports = _exports(owner, chosen, out) if with_exports else []

    warnings = _search_index_warnings(owner, chosen)
    for name, db, access in copied_keys:
        if access == "write":
            warnings.append(f"Key '{name}' (database {db}) has WRITE access. If it is inside a public website's code, "
                            "anyone can change that data. Prefer a read key there.")
    public_url = f"https://{domain}" if domain else "http://YOUR_SERVER_IP:8000"
    start = ("    docker compose up -d --build\n\nOpen ports 80 and 443 on the server's firewall. The first start asks Caddy for your https "
             f"certificate, so `{domain}` must already point to this server (DNS A record)." if domain else
             "    docker compose up -d --build\n\nThis serves plain http on port 8000 (open it in the firewall). "
             "To get https, build the bundle again with `--domain your.domain.com`.")
    guide = GUIDE.format(
        title=os.path.basename(out) or "your app", owner=account, public_url=public_url,
        health_url=(public_url if domain else "http://localhost:8000") + "/health", start=start,
        summary=(f"It contains: databases {', '.join(chosen)}; account '{account}'; "
                 f"{len(copied_keys)} project key(s)." + (" Migration files are in `exports/`." if exports else "")),
        origins_note="" if origin_list else "\n  **It is empty right now**: add your website's address before you go live (browsers will block the calls otherwise).",
        keys_note=(f"\nYour {len(copied_keys)} existing project key(s) were copied (only their hashes), so they keep working." if copied_keys
                   else "\nNo project keys were copied. Make one with the `new-key` command below."),
        warnings=("\n## Warnings\n" + "\n".join("* " + w for w in warnings)) if warnings else "")
    _write(os.path.join(out, "README-DEPLOY.md"), guide)
    return {"out": out, "databases": chosen, "account": account, "keys": copied_keys, "exports": exports,
            "warnings": warnings, "domain": domain, "origins": origin_list}


def make_backup(target):
    """A consistent zip of data/ and users.db (the live SQLite file is copied with SQLite's own backup, which is safe while running)."""
    target = os.path.abspath(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp_db = target + ".users.tmp"
    count = 0
    try:
        users_db = paths.users_db_path()
        has_users = os.path.exists(users_db)
        if has_users:
            src = sqlite3.connect(users_db)
            dst = sqlite3.connect(tmp_db)
            with dst:
                src.backup(dst)
            src.close()
            dst.close()
        with zipfile.ZipFile(target + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
            root = paths.data_root()
            for folder, _, files in os.walk(root):
                for f in sorted(files):
                    if f.endswith(".tmp"):
                        continue
                    full = os.path.join(folder, f)
                    z.write(full, os.path.join("data", os.path.relpath(full, root)))
                    count += 1
            if has_users:
                z.write(tmp_db, "users.db")
            z.writestr("BACKUP-INFO.txt", f"Own_LocalDB backup made {datetime.now().isoformat(timespec='seconds')}\n"
                                          "Restore: unzip into the server's state folder (XDB_HOME), keeping data/ and users.db.\n")
        os.replace(target + ".tmp", target)
    finally:
        for p in (tmp_db, target + ".tmp"):
            try:
                os.remove(p)
            except OSError:
                pass
    return count, has_users


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m xdb.deploy", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bundle")
    b.add_argument("user")
    b.add_argument("--db", action="append", help="a database to include (repeat for several; default: all of them)")
    b.add_argument("--out", default="golive")
    b.add_argument("--domain")
    b.add_argument("--origins", default="")
    b.add_argument("--no-keys", action="store_true")
    b.add_argument("--with-exports", action="store_true")
    b.add_argument("--force", action="store_true")
    k = sub.add_parser("backup")
    k.add_argument("target")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "bundle":
            r = build_bundle(args.user, args.db, args.out, args.domain, args.origins, not args.no_keys, args.with_exports, args.force)
            print(f"Bundle ready in {r['out']}")
            print(f"  databases : {', '.join(r['databases'])}")
            print(f"  account   : {r['account']} (becomes the admin of the server)")
            print(f"  keys      : {len(r['keys'])} copied")
            for name, label, line in r["exports"]:
                print(f"  export    : {name} -> {label}: {line}")
            for w in r["warnings"]:
                print(f"  WARNING   : {w}")
            if not r["origins"]:
                print("  NOTE      : XDB_CORS_ORIGINS is empty. Edit .env and add your website address.")
            print(f"\nNext: open {os.path.join(r['out'], 'README-DEPLOY.md')} and follow it.")
        else:
            count, has_users = make_backup(args.target)
            print(f"Backup written to {os.path.abspath(args.target)} ({count} data file(s){', accounts and keys' if has_users else ''}).")
    except XdbError as e:
        print(f"Error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
