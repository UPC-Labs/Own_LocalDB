# Going live with golive

This folder is a complete copy of the server: its code, your database(s), your account and your project keys.
It contains: databases demo, school, shop; account 'root'; 1 project key(s). Migration files are in `exports/`.

## 0. What you need
* A computer that is always on and reachable from the internet: a cheap VPS (any provider), or a hosting service that runs Docker.
* Docker (https://docs.docker.com/engine/install/). Nothing else: Python is inside the container.
* (Recommended) a domain name pointing to the server, so you get https.

## 1. Look at `.env`
* `XDB_SECRET_KEY` was generated for you. It signs login tokens. Keep `.env` private: never commit it, never share it.
* `XDB_CORS_ORIGINS` = the web address(es) of YOUR website, e.g. `https://myapp.com`. Only those sites may call the API from a browser.
* `XDB_ALLOW_REGISTER=false`: strangers cannot sign up. Add accounts yourself (step 4).

## 2. Start it
    docker compose up -d --build

This serves plain http on port 8000 (open it in the firewall). To get https, build the bundle again with `--domain your.domain.com`.

Check:  `curl http://localhost:8000/health`   ->   {"status":"ok"}

## 3. Point your app at the server
Same keys, new address. In your React app's `.env.production`:

    VITE_XDB_URL=http://YOUR_SERVER_IP:8000
    VITE_XDB_KEY=<the same project key you used locally>
    VITE_XDB_DB=<database name>

Flutter: `XdbClient(url: 'http://YOUR_SERVER_IP:8000', apiKey: '...', database: '...')`.
Then build and host your frontend (Netlify, Vercel, GitHub Pages, Firebase Hosting ...: `npm run build` and upload `dist/`).

Your 1 existing project key(s) were copied (only their hashes), so they keep working.

## 4. Everyday commands (run in this folder on the server)
    docker compose logs -f xdb                              # watch it run
    docker compose exec xdb python -m xdb.admin add-user NEWNAME     # create another account
    docker compose exec xdb python -m xdb.admin new-key root DATABASE read "my website"   # make a key
    docker compose exec xdb python -m xdb.admin keys root
    docker compose exec xdb python -m xdb.admin revoke-key root 1
    docker compose up -d --build                            # after you change anything here

Log in at `http://YOUR_SERVER_IP:8000/ui` with your usual username and password to browse data and use the console.

## 5. Back up (do this regularly!)
    docker compose exec xdb python -m xdb.deploy backup /var/lib/xdb/backups/backup.zip
    docker compose cp xdb:/var/lib/xdb/backups ./backups
Copy `backups` somewhere else (your own computer, cloud storage). A server disk can fail.

## 6. Security checklist
* [ ] Use https (set a domain). With plain http, passwords and keys travel readable.
* [ ] `.env` is private and not in git.
* [ ] Put keys that sit inside a public website's code on **read** access only: anyone can read them in the browser.
      For writing data from a website, send it through your own backend that holds a write key.
* [ ] Keep `XDB_ALLOW_REGISTER=false`.
* [ ] Back up. Test restoring once.

## 7. Using a hosting service instead of your own server (Render, Railway, Fly.io ...)
Push this folder to a PRIVATE git repository (it contains account and key hashes), create a "web service" from the Dockerfile,
add a persistent disk mounted at `/var/lib/xdb`, and copy the lines of `.env` into the service's environment settings.
The service gives you the https address; use it as `XDB_CORS_ORIGINS` partner and as your app's URL.

## 8. Limits (honest)
Data is stored in JSON files and handled by one process: good for prototypes, college projects and small sites
(hundreds of users, thousands of rows). If you outgrow it, `exports/` (made with `--with-exports`) holds files to import into
PostgreSQL, MySQL, SQLite or MongoDB, and your app can then switch to that database.

## Warnings
* Database 'demo': its search index was built with Ollama. The server needs Ollama too (and 'ollama pull nomic-embed-text'), or rebuild it with XDB_EMBED_PROVIDER=builtin.
* Key 'demo' (database demo) has WRITE access. If it is inside a public website's code, anyone can change that data. Prefer a read key there.
