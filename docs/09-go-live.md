# 09 - Go live: deploy your database and app to the internet

*Module M10.*

**In plain words:** turn your local project into a folder you can upload to a server. It includes the server code, your databases, your account, your project keys (so your app keeps working with the **same** keys), a Docker setup, automatic HTTPS if you give a domain, and a step-by-step guide.

**Setup:** [00-install.md](00-install.md). To actually host it you need a server or hosting service that runs Docker (Docker itself was **not** built or run in this project's own tests).

## Use it

```powershell
python -m xdb.deploy bundle YOUR_USER --domain api.mysite.com --origins https://mysite.com --with-exports
python -m xdb.deploy bundle YOUR_USER --db mydb ...        # only one database
python -m xdb.deploy backup backups\today.zip              # a backup of everything
```

This creates a `golive\` folder with `Dockerfile`, `docker-compose.yml`, `.env` (fresh secret), your data, and `README-DEPLOY.md` (follow it). `--with-exports` adds migration files for PostgreSQL, MySQL, SQLite, MongoDB and CSV in `golive\exports\`.

Production switches (environment variables): `XDB_ENV=production` (API docs off, only `XDB_CORS_ORIGINS` sites allowed), `XDB_ALLOW_REGISTER=false` (no public sign-up; add people with `python -m xdb.admin add-user NAME`), `PORT`, `XDB_HOST`. Run without the console: `python -m xdb.server`. Check with `GET /health`.

Then change your app's `url` to your domain and keep the same key. Use `read` keys on public sites.

## Test it

```powershell
python -m pytest tests/deploy -q
```

Expected: **19 passed**.

Manual: run the `bundle` command, then open `golive\README-DEPLOY.md` and check that `golive\.env` contains a long `XDB_SECRET_KEY`. Run `python -m xdb.deploy backup b.zip` and open `b.zip`. Expected: your `data` files and no plain-text passwords.

## Limits

JSON files and one server process suit prototypes, college projects and small sites. Back up regularly.
