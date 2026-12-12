"""Starts the MCP server for AI apps. Usage:  python mcp_server.py --user YOU --db demo [--access read|write]
Run  python -m xdb.mcp config --user YOU --db demo  to get the settings for Claude Desktop."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xdb.mcp.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
