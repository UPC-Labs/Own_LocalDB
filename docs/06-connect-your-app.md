# 06 - Connect your React, Vue or Flutter app (project keys and client libraries)

*Modules M7b and M7c.*

**In plain words:** your front-end app talks to Own_LocalDB using a **project key**, a password-like code that works for **one database only**. A small client library hides the HTTP details.

**Setup:** [00-install.md](00-install.md). Node.js 18+ only if you use the JavaScript example.

## The 3 steps

1. Start Own_LocalDB (keep the window open).
2. Make a key. Web app: **Project keys** (lock icon in the left rail) -> choose database and `read` or `write` -> **Create key**, and copy it (it is shown once). Or:
   ```powershell
   python -m xdb.admin new-key YOUR_USER demo write "my app"
   python -m xdb.admin keys YOUR_USER
   python -m xdb.admin revoke-key YOUR_USER 1
   ```
3. Use the client library.

A key is limited to one database, cannot manage keys or users, never expires until revoked, and only its hash is stored. Anyone who can read your app's code can read the key inside it, so **use a `read` key on public websites**.

### JavaScript / React / Vue (`clients/js`)

Copy `clients/js/xdb-client.js` into your project's `src` folder:

```js
import { XdbClient } from "./xdb-client.js";
const db = new XdbClient({ url: "http://127.0.0.1:8000", apiKey: "xdb_...", database: "demo" });

const { rows, total } = await db.table("users").where("city = ?", ["Chennai"]).orderBy("-id").limit(10).get();
await db.table("users").insert({ name: "Anu", city: "Madurai" });
await db.table("users").where("id = ?", [1]).update({ city: "Salem" });
await db.table("users").where("id = ?", [1]).remove();
```

Values in `[ ]` are escaped for you. `update()` and `remove()` refuse to run without `where()`.

* No-build demo: `cd clients\js; python -m http.server 5500`, open http://127.0.0.1:5500/examples/demo.html.
* React demo: `cd clients\js\examples\react-vite; npm install`, copy `.env.example` to `.env` (fill `VITE_XDB_URL`, `VITE_XDB_KEY`, `VITE_XDB_DB`), `npm run dev`.

### Flutter / Dart (`clients/dart`)

```yaml
dependencies:
  xdb_client:
    path: ../Own_LocalDB/clients/dart
```
```dart
final db = XdbClient(url: 'http://10.0.2.2:8000', apiKey: 'xdb_...', database: 'demo');
final result = await db.table('users').where('city = ?', ['Chennai']).limit(10).get();
```

Android emulator: `http://10.0.2.2:8000`. A real phone on your Wi-Fi: start with `$env:XDB_HOST = "0.0.0.0"` and use your computer's address (trusted networks only). Android needs `android:usesCleartextTraffic="true"` while developing over http. Full notes: `clients/README.md`.

## Test it

```powershell
python -m pytest tests/server/test_project_keys.py tests/clients -q
```

Expected: **18 passed** (the JavaScript client test is skipped if Node.js is missing).

Manual: create a **read** key, then
```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/db/demo/tables -Headers @{ "X-API-Key" = "xdb_yourkey" }
```
Expected: the table list. A `POST` of a row with the same read key: expected `403`.

## Limits

The Dart client is written and reviewed but was **not run** on a device in the project's own tests. Treat it as a starting point.
