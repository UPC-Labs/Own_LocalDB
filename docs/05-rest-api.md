# 05 - REST API and web server

*Module M7.*

**In plain words:** Own_LocalDB is also a small web server. Any website or app can read and write its data over HTTP, using the same rules as the console.

**Setup:** [00-install.md](00-install.md). Start the app; the API is at `http://127.0.0.1:8000`. Interactive documentation with a "Try it" button: **http://127.0.0.1:8000/docs**.

## Use it (PowerShell)

```powershell
$base = "http://127.0.0.1:8000"
$t = (Invoke-RestMethod "$base/login" -Method Post -ContentType "application/json" -Body '{"username":"ram","password":"your-password"}').token
$h = @{ Authorization = "Bearer $t" }
Invoke-RestMethod "$base/api/databases" -Headers $h
Invoke-RestMethod "$base/api/db/shop/tables" -Headers $h
Invoke-RestMethod "$base/api/db/shop/tables/users/rows?where=age%20%3E%2018&order=-age&limit=20" -Headers $h
Invoke-RestMethod "$base/api/db/shop/tables/users/rows" -Headers $h -Method Post -ContentType "application/json" -Body '{"values":{"name":"Anu","city":"Madurai"}}'
Invoke-RestMethod "$base/api/db/shop/execute" -Headers $h -Method Post -ContentType "application/json" -Body '{"command":"select * from users"}'
```

| Call | Purpose |
|---|---|
| `POST /login`, `POST /register`, `GET /me` | accounts |
| `GET/POST /api/databases`, `DELETE /api/databases/{db}` | databases |
| `GET /api/db/{db}/tables`, `.../tables/{t}` | structure |
| `GET/POST/PATCH/DELETE /api/db/{db}/tables/{t}/rows` | rows (`PATCH` and `DELETE` always need `?where=`) |
| `POST /api/db/{db}/execute {"command": "..."}` | any data command |
| `GET /api/db/{db}/diagram`, `GET /api/db/{db}/ddl` | ER data, `CREATE TABLE` text ([14-workbench.md](14-workbench.md)) |
| `GET /health` | for hosting checks |

Browser JavaScript on localhost ports 3000, 3001, 4200, 5173, 5500, 8080 may call the API. Add more with `XDB_CORS_ORIGINS=https://mysite.com`.

Not available over the API: transactions, switching databases, export and import (use the console).

## Test it

```powershell
python -m pytest tests/server/test_data_api.py -q
```

Expected: **49 passed**.

Manual: with the app running, open http://127.0.0.1:8000/docs, press **Authorize** after calling `/login`, then **Try it out** on `GET /api/databases`. Expected: your database list as JSON. Without logging in, expected: `401 Not authenticated`.

## Limits

One server process and JSON files: good for prototypes and small sites. See [09-go-live.md](09-go-live.md).
