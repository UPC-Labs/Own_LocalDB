"""M9: an MCP server, so AI apps (Claude Desktop and others) can look at, and with a write key change, one database.

    python -m xdb.mcp config --user YOU --db demo           prints the settings to paste into Claude Desktop
    python mcp_server.py --user YOU --db demo [--access read|write]
    python mcp_server.py --key xdb_...                       (or env XDB_MCP_KEY) use a project key instead
"""
