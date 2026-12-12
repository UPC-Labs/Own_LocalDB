"""python -m xdb.mcp ...   (or  python mcp_server.py ...  from the project folder)"""
import argparse
import json
import os
import sys

from .. import paths
from ..errors import XdbError
from .identity import Identity
from .server import McpServer


def _config(args):
    project = paths.home() or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    launcher = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "mcp_server.py")
    server_args = [launcher, "--user", args.user, "--db", args.db, "--access", args.access]
    snippet = {"mcpServers": {f"own-localdb-{args.db}": {"command": sys.executable, "args": server_args,
                                                          "env": {"XDB_HOME": project}}}}
    print("Add this to Claude Desktop's config file (merge it with what is already there), then restart Claude Desktop:\n")
    print(json.dumps(snippet, indent=2))
    print("\nWhere is the file?")
    print("  Windows : %APPDATA%\\Claude\\claude_desktop_config.json   (Claude Desktop > Settings > Developer > Edit Config)")
    print("  macOS   : ~/Library/Application Support/Claude/claude_desktop_config.json")
    if args.access == "write":
        print("\nNOTE: write access lets the AI change this database (it must give the number of rows it expects to change).")
        print("      A read-only connection is safer; use it unless you need the AI to edit data.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xdb.mcp", description=__doc__)
    sub = parser.add_subparsers(dest="cmd")
    c = sub.add_parser("config", help="print the settings to paste into Claude Desktop")
    c.add_argument("--user", required=True)
    c.add_argument("--db", required=True)
    c.add_argument("--access", choices=["read", "write"], default="read")
    parser.add_argument("--key", help="a project key (or set XDB_MCP_KEY)")
    parser.add_argument("--user")
    parser.add_argument("--db")
    parser.add_argument("--access", choices=["read", "write"], default="read")
    args = parser.parse_args(argv)
    if args.cmd == "config":
        return _config(args)
    try:
        key = args.key or os.environ.get("XDB_MCP_KEY")
        if key:
            ident = Identity.from_key(key)
        elif args.user and args.db:
            ident = Identity.local(args.user, args.db, args.access)
        else:
            print("Give a project key (--key or XDB_MCP_KEY) or both --user and --db.", file=sys.stderr)
            return 2
        ident.session()                                   # fail early, with a clear message, if the database is missing
    except XdbError as e:
        print(f"[xdb-mcp] {e}", file=sys.stderr)
        return 2
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n") if stream is sys.stdout else stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    print(f"[xdb-mcp] ready: {ident.username} / {ident.database} / {ident.access}", file=sys.stderr, flush=True)
    McpServer(ident).serve(sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
