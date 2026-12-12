# 08 - MCP server: let Claude Desktop use your database

*Module M9.*

**In plain words:** MCP is a standard way for an AI app, such as **Claude Desktop**, to use tools. This feature lets Claude Desktop look at (and, if you allow it, change) **one** of your databases. It talks to your own computer only.

**Setup:** [00-install.md](00-install.md), plus Claude Desktop installed. No extra packages.

## Use it

1. Print the settings to paste (second PowerShell window, see 00-install section B):
   ```powershell
   python -m xdb.mcp config --user YOURNAME --db DBNAME            # read-only (default)
   python -m xdb.mcp config --user YOURNAME --db DBNAME --write    # only if you want Claude to change data
   python -m xdb.mcp config --key xdb_yourprojectkey               # or use a project key (the key is not printed back)
   ```
2. Open Claude Desktop -> **Settings -> Developer -> Edit Config**. That opens `claude_desktop_config.json`. Merge the printed `mcpServers` block into it (keep any `preferences` block that is already there). Save and restart Claude Desktop.
3. Ask Claude: "List the tables in my database" or "How many rows are in each table?"

* One connection = one user + one database + **read** or **write**. Read connections cannot even see the write tools.
* Read tools: `list_tables`, `describe_table`, `get_rows`, `query` (select only), `search_text`, `check_data`.
* Write tools (write access only): `insert_rows` (max 100), `update_rows`, `delete_rows`. Update and delete need a `where` **and** `expected_rows`; if the real count differs, nothing is changed.
* Revoke the key or change the account's role and the AI is limited at once. Answers are capped (200 rows, 30000 characters). Row text is treated as untrusted data, and the AI is told not to follow instructions found in rows.
* Run by hand to see messages: `python mcp_server.py --user YOURNAME --db DBNAME`.

## Test it

```powershell
python -m pytest tests/mcp -q
```

Expected: **25 passed**.

Manual: after step 2, ask Claude "describe the table users". Expected: columns and types. Ask "delete all users" on a read connection. Expected: Claude says it has no such tool.

## Limits

Claude Desktop must run on the same computer. Do not give write access to a database you cannot afford to lose; take a backup first ([09-go-live.md](09-go-live.md), `xdb.deploy backup`).
