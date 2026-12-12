# Connect your app to Own_LocalDB

## The 3 steps

1. **Start the database server:** `python main.py` (keep it running).
2. **Make a project key** for your app. Either click **Keys** in the web app (http://127.0.0.1:8000/ui), or run
   `python -m xdb.admin new-key YOUR_USER demo write "my app"`. It prints the key once, plus `.env` lines to paste.
3. **Use the client library** in your app (below).

A key works for ONE database of ONE user, with `read` or `write` access, and never expires until you revoke it
(`python -m xdb.admin revoke-key YOUR_USER 1`, or the Revoke button). Anyone who can read your app's code can read the key
inside it, so for public websites use a **read** key, or call the database from your own backend.

## React / Vue / plain JavaScript  (`clients/js`)

Copy `clients/js/xdb-client.js` into your project's `src` folder, then:

```js
import { XdbClient } from "./xdb-client.js";
const db = new XdbClient({ url: "http://127.0.0.1:8000", apiKey: "xdb_...", database: "demo" });

const { rows, total } = await db.table("users").where("city = ?", ["Chennai"]).orderBy("-id").limit(10).get();
await db.table("users").insert({ name: "Anu", city: "Madurai" });          // or insert([{...}, {...}])
await db.table("users").where("id = ?", [1]).update({ city: "Salem" });
await db.table("users").where("id = ?", [1]).remove();
await db.execute("make notes (id INT PRIMARY KEY AUTO_INCREMENT, text TEXT)");   // any command
```

* Values in the `[ ]` list are escaped for you; never build conditions by gluing strings together.
* `update()` and `remove()` refuse to run without `where()`.
* Without a key you can log in instead: `await db.login("user", "password")` (login tokens last 1 hour).
* Examples: `clients/js/examples/demo.html` (no build tools; run `python -m http.server 5500` inside `clients/js`
  and open http://127.0.0.1:5500/examples/demo.html) and `clients/js/examples/react-vite` (`npm install`, copy
  `.env.example` to `.env`, `npm run dev`).
* Websites on localhost ports 3000, 3001, 4200, 5173, 5500, 8080 are allowed. For other addresses:
  `XDB_CORS_ORIGINS=https://mysite.com python main.py`.

## Flutter / Dart  (`clients/dart`)

Copy `clients/dart` into your project (or add it as a path dependency):

```yaml
dependencies:
  xdb_client:
    path: ../Own_LocalDB/clients/dart
```

```dart
final db = XdbClient(url: 'http://10.0.2.2:8000', apiKey: 'xdb_...', database: 'demo');
final result = await db.table('users').where('city = ?', ['Chennai']).orderBy(['-id']).limit(10).get();
await db.table('users').insert({'name': 'Anu', 'city': 'Madurai'});
await db.table('users').where('id = ?', [1]).update({'city': 'Salem'});
```

* **Android emulator:** use `http://10.0.2.2:8000` (that is your computer). Desktop, web and iOS simulator: `http://127.0.0.1:8000`.
* **Plain http on Android** needs `android:usesCleartextTraffic="true"` on `<application>` in
  `android/app/src/main/AndroidManifest.xml` while developing.
* **A real phone on your Wi-Fi:** start the server with `XDB_HOST=0.0.0.0` and use your computer's address
  (e.g. `http://192.168.1.20:8000`). Only do this on a network you trust.
* Flutter **web** runs in a browser, so it needs its address in `XDB_CORS_ORIGINS` (Flutter picks a random port).
