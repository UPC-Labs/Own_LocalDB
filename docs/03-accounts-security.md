# 03 - Accounts, roles and private data

*Module M5.*

**In plain words:** people log in with a user name and password. Everyone's databases are private, even from the admin. Roles decide what a person can do.

**Setup:** [00-install.md](00-install.md).

## Use it

* **Create the first account** in the web app (**Create account**) or when the console asks. The **first account becomes the admin**.
* Passwords: 8 to 72 bytes, stored only as hashes. User names: 3 to 32 letters, numbers, `-` or `_`, not case sensitive. 5 wrong passwords lock that name for 5 minutes.
* Roles: `admin` and `user` can do everything on their own data. `viewer` is read-only. Only an admin manages accounts. **Nobody** can open another person's databases.
* Login tokens last `XDB_TOKEN_MINUTES` (default 60). A deleted account or a changed role takes effect immediately.
* Secret key: set `XDB_SECRET_KEY` (32+ characters), or one is created once in `.xdb_secret`. Keep that file private.

Manage accounts from a second PowerShell window (see [00-install.md](00-install.md), section B):

```powershell
python -m xdb.admin list
python -m xdb.admin add-user NAME
python -m xdb.admin set-role NAME admin|user|viewer
python -m xdb.admin passwd NAME
python -m xdb.admin delete NAME            # their data folder is kept
python -m xdb.admin adopt-legacy NAME      # move old databases from the project folder into NAME's private folder
```

API: `POST /register`, `POST /login`, `GET /me`, and for admins `GET /admin/users`, `PUT /admin/users/{name}/role`, `DELETE /admin/users/{name}`. In the console type `logout` to switch user.

## Test it

```powershell
python -m pytest tests/core/test_permissions_and_isolation.py tests/server/test_security.py tests/server/test_api.py -q
```

Expected: **66 passed**.

Manual:

1. Create account `ram` (becomes admin) and `sita`. Run `python -m xdb.admin list`. Expected: both listed, `ram` as admin.
2. `python -m xdb.admin set-role sita viewer`. Log in as `sita` in the web app. Try **Add row** on a table. Expected: refused (read-only).
3. Log in as `sita` and look at the databases. Expected: you see none of `ram`'s databases.

## Limits

Accounts are stored in a local SQLite file (`users.db`). For many users or a public service, use the go-live guide ([09-go-live.md](09-go-live.md)) and keep `XDB_ALLOW_REGISTER=false`.
