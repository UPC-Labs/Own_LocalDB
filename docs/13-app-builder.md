# 13 - App Builder

*Module M14.*

**In plain words:** describe an app in a sentence. The AI designs the tables, you review them, and one click creates the database **and a working web page** (list, search, add, edit, delete) that uses it.

**Setup:** [00-install.md](00-install.md) with Ollama.

## Use it

Web app: **App Builder** (cube icon in the left rail) -> name, description -> **Design it** -> read the plan -> **Create the app** -> **Open your app**.

Console:
```
buildapp library: books, members and who borrowed which book
```
then `yes`.

What you get: the database (named after the app), its tables, a **write** project key, and the folder `Downloads\<you>\apps\<name>\` with `index.html`, `config.js` and `README.txt`. While the server runs locally, open it at `/apps/<your user>/<name>/`.

* The AI only proposes `make` and `index` commands (at most 8 tables, 20 columns each). The web page is a fixed, reviewed template; the AI's text goes in as plain data and is shown as text, never as code.
* Nothing is created until you confirm. If something fails, the new database is removed. An existing database or folder is never overwritten.
* `config.js` holds the project key. For a public website create a **read** key and put a login in front.
* Going live: [09-go-live.md](09-go-live.md). The `/apps/...` route is off when `XDB_ENV=production`; upload the folder to any static host and set `url` in `config.js`.

## Test it

```powershell
python -m pytest tests/ai/test_appbuilder.py tests/server/test_app_builder_api.py -q
```

Expected: **24 passed**.

Manual: **App Builder**, name `library`, description `books, members and who borrowed which book`, **Design it**. Expected: tables like `books`, `members`, `borrows`. **Create the app**, open it, add a book, edit it, search for it, delete it.

## Limits

The 3B model sometimes needs a second try or a more specific description. Plans over the size limits are refused.
