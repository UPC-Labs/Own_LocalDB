"""Account tools for whoever runs this computer.   python -m xdb.admin <command>

    list                       show all accounts and roles
    add-user USER [ROLE]       create an account from the terminal (asks for the password)
    set-role USER ROLE         ROLE is admin, user or viewer
    delete USER                remove an account (its data folder is kept)
    passwd USER                set a new password
    new-key USER DB [read|write] [NAME]   create a project key for an app (shown once)
    keys USER                  list a user's project keys
    revoke-key USER ID         stop a project key from working
    adopt-legacy USER          move old databases (from before accounts existed) into USER's private folder
"""
import argparse
import getpass
import os
import shutil
import sys

from .core import storage


def _db():
    from .server.models import SessionLocal, init_db
    init_db()
    return SessionLocal()


def adopt_legacy(username, source=".", target_root=None):
    """Move *.json database files found in `source` into data/<username>/. Returns the names moved."""
    from . import paths
    folder = os.path.join(target_root or paths.data_root(), username.lower())
    os.makedirs(folder, exist_ok=True)
    moved = []
    for fname in sorted(os.listdir(source)):
        path = os.path.join(source, fname)
        if not fname.endswith(".json") or not os.path.isfile(path):
            continue
        try:
            data = storage.load(path)
        except Exception:
            continue
        if not isinstance(data, dict) or storage.detect_type(data) not in ("sql", "nosql", "empty"):
            continue
        dest = os.path.join(folder, fname)
        if os.path.exists(dest):
            print(f"  skipped {fname}: {dest} already exists")
            continue
        shutil.move(path, dest)
        moved.append(fname[:-5])
    return moved


def main(argv=None):
    from .server import users

    parser = argparse.ArgumentParser(prog="python -m xdb.admin", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("add-user"); p.add_argument("user"); p.add_argument("role", nargs="?", default=None)
    p = sub.add_parser("set-role"); p.add_argument("user"); p.add_argument("role")
    p = sub.add_parser("delete"); p.add_argument("user")
    p = sub.add_parser("passwd"); p.add_argument("user")
    p = sub.add_parser("new-key"); p.add_argument("user"); p.add_argument("database")
    p.add_argument("access", nargs="?", default="write"); p.add_argument("name", nargs="?", default="")
    p = sub.add_parser("keys"); p.add_argument("user")
    p = sub.add_parser("revoke-key"); p.add_argument("user"); p.add_argument("key_id", type=int)
    p = sub.add_parser("adopt-legacy"); p.add_argument("user")
    args = parser.parse_args(argv)

    db = _db()
    try:
        if args.cmd == "list":
            rows = users.list_users(db)
            print("\n".join(f"{r['username']:<20} {r['role']}" for r in rows) if rows else "No accounts yet.")
        elif args.cmd == "add-user":
            pw = getpass.getpass("Password for the new account: ")
            if pw != getpass.getpass("Repeat the password: "):
                print("The passwords do not match."); return 1
            u = users.create_user(db, args.user, pw)
            if args.role and args.role != u.role:
                u = users.set_role(db, u.username, args.role)
            print(f"Account '{u.username}' created ({u.role}).")
        elif args.cmd == "set-role":
            u = users.set_role(db, args.user, args.role)
            print(f"{u.username} is now {u.role}.")
        elif args.cmd == "delete":
            users.delete_user(db, args.user)
            print(f"Deleted {args.user}. Their data folder was kept.")
        elif args.cmd == "passwd":
            pw = getpass.getpass("New password: ")
            users.reset_password(db, args.user, pw)
            print("Password changed.")
        elif args.cmd == "new-key":
            from .server import apikeys
            rec, key = apikeys.create_key(db, args.user, args.name, args.database, args.access)
            print(f"Project key #{rec.id} for database '{rec.database}' ({rec.access} access). Copy it now, it is shown only once:\n")
            print(f"    {key}\n")
            print("Put these in your app's .env file:")
            print("    VITE_XDB_URL=http://127.0.0.1:8000        (React + Vite; for Create React App use REACT_APP_XDB_URL)")
            print(f"    VITE_XDB_KEY={key}")
            print(f"    VITE_XDB_DB={rec.database}")
        elif args.cmd == "keys":
            from .server import apikeys
            rows = apikeys.list_keys(db, args.user)
            for r in rows:
                state = "REVOKED" if r["revoked"] else "active"
                print(f"#{r['id']:<4} {r['prefix']:<14} {r['database']:<16} {r['access']:<6} {state:<8} {r['name']}")
            if not rows:
                print("No project keys.")
        elif args.cmd == "revoke-key":
            from .server import apikeys
            apikeys.revoke(db, args.user, args.key_id)
            print(f"Key {args.key_id} revoked.")
        elif args.cmd == "adopt-legacy":
            user = users.find_user(db, args.user)
            if not user:
                print("User not found."); return 1
            moved = adopt_legacy(user.username)
            print(f"Moved {len(moved)} database(s) to data/{user.username.lower()}/: {', '.join(moved) or '-'}")
    except users.UserError as e:
        print(e.message)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
