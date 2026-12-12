# 00 - Install and run Own_LocalDB

This page is the one place for installing, starting, updating and removing Own_LocalDB. Every feature guide (`01-...` to `14-...`) says "see 00-install" for the setup, so do this first.

**What you need:** a Windows 10/11 computer (Linux and macOS also work, see "Manual install"), an internet connection for the first install, and about 4 GB of free disk space (most of it is the AI model). No graphics card is needed. No administrator rights are needed.

---

## A. One-line install (Windows)

Open **PowerShell** (Start menu, type `powershell`, Enter) and paste:

```powershell
irm https://raw.githubusercontent.com/YOUR_GITHUB_USER/Own_LocalDB/main/install.ps1 | iex
```

Replace `YOUR_GITHUB_USER` with the GitHub account that hosts your copy of the project. (Section D below shows how to put the project on GitHub in 5 minutes. Until you do, use the "no GitHub" option.)

`irm` is short for `Invoke-RestMethod`: it downloads the installer text, and `iex` (`Invoke-Expression`) runs it. Anything you pipe into `iex` runs with your rights, so the safe habit is to read the script first: open the same address in your browser, or download it and open it in Notepad.

### What the installer does (5 steps, it prints each one)

| Step | What happens | If it is already there |
|---|---|---|
| 1. Python | Looks for Python 3.11 or newer. If missing, installs Python 3.12 with `winget` (for your user only). | Skipped |
| 2. Project files | Downloads the project, puts it in `%USERPROFILE%\Own_LocalDB`. | On a second run it **updates the code and keeps your data** (`data\`, `users.db`, `.xdb_secret`, `Downloads\`) |
| 3. Packages | Makes a private Python environment (`.venv` inside the folder) and installs `requirements.txt`. Nothing is installed system-wide. | Re-checks quickly |
| 4. Ollama | Installs Ollama (the free local AI) with `winget`, or from ollama.com if `winget` is missing. Starts it. Downloads two models: `llama3.2:3b` (about 2 GB, answers questions) and `nomic-embed-text` (about 270 MB, search by meaning). | Skipped / models not downloaded twice |
| 5. Shortcut | Puts an **Own_LocalDB** shortcut on your Desktop. | Replaced |

When it prints **Done.**, start the app with the Desktop shortcut (or double-click `start.cmd` in the install folder), then open **http://127.0.0.1:8000/ui**.

### Options

Download the installer and run it with switches:

```powershell
irm https://raw.githubusercontent.com/YOUR_GITHUB_USER/Own_LocalDB/main/install.ps1 -OutFile install.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -SkipModels -RunTests
```

Or keep the one-liner and set an environment variable to `1` before it (it only lasts for that PowerShell window):

```powershell
$env:XDB_SKIP_MODELS = "1"
irm https://raw.githubusercontent.com/YOUR_GITHUB_USER/Own_LocalDB/main/install.ps1 | iex
```

| Switch | Environment variable | Meaning |
|---|---|---|
| `-InstallDir C:\Tools\xdb` | `XDB_INSTALL_DIR` | Install somewhere else (default `%USERPROFILE%\Own_LocalDB`) |
| `-ZipUrl https://.../project.zip` | `XDB_ZIP_URL` | Download the project from another address |
| `-ZipSha256 ABC...` | `XDB_ZIP_SHA256` | Refuse to install unless the download has this SHA-256 checksum |
| `-FromZip C:\Downloads\Own_LocalDB.zip` | `XDB_FROM_ZIP` | Install from a zip already on this computer (the packages and models still need internet) |
| `-SkipOllama` | `XDB_SKIP_OLLAMA=1` | Do not install Ollama. Everything works except the AI features. |
| `-SkipModels` | `XDB_SKIP_MODELS=1` | Install Ollama but do not download the models now |
| `-NoShortcut` | `XDB_NO_SHORTCUT=1` | No Desktop shortcut |
| `-RunTests` | `XDB_RUN_TESTS=1` | Run the whole test suite at the end (about 2 minutes) |
| `-Start` | `XDB_START=1` | Start Own_LocalDB when the install finishes |

### No GitHub? Install from the zip you already have

```powershell
# 1. Save the installer next to the zip. 2. Run:
powershell -ExecutionPolicy Bypass -File .\install.ps1 -FromZip .\Own_LocalDB_M15_UI.zip
```

(Unzip once, open the folder, and `install.ps1` is inside it. The zip's own folder name does not matter.)

### Update later

Run the same one-liner again. It replaces the code and keeps your databases, accounts and exports.

---

## B. Starting and using it

**Start:** Desktop shortcut **Own_LocalDB**, or double-click `start.cmd` in the install folder.
It starts Ollama if needed, opens your browser at **http://127.0.0.1:8000/ui**, and leaves a black window open.

That black window is the server **and** the console. Closing it stops Own_LocalDB. In it you can type commands (`create database demo`, `use demo`, `ask ...`, `exit`).

You will often need a **second PowerShell window** for the `python -m ...` commands in the feature guides:

```powershell
cd $HOME\Own_LocalDB
.\.venv\Scripts\Activate.ps1        # now "python" means the project's Python
```

If PowerShell says scripts are disabled, run `Set-ExecutionPolicy -Scope Process Bypass` first (it only affects that window), or skip activation and write `.\.venv\Scripts\python.exe` instead of `python`.

**First 5 minutes**

1. Open http://127.0.0.1:8000/ui and press **Create account**. The first account becomes the admin. Passwords need 8 or more characters.
2. Log in. In the left navigator press **+** and create a database called `demo`.
3. Press **Ctrl+K**, type `design`, and in the AI panel (right side, amber) choose **Do**. Type `design a library with books and members`, read the plan, press **Yes, do it**.
4. Open the **ER diagram** button in the left rail. Your tables are drawn.
5. In the AI panel choose **Chat** and ask `how many rows are in each table?`

---

## C. Manual install (any computer)

Use this on Linux or macOS, or if you do not want to run the installer.

**Windows (PowerShell):**

```powershell
# 1. Python 3.11 or newer: https://www.python.org/downloads/  (tick "Add python.exe to PATH")
python --version

# 2. The project: unzip it, then
cd Own_LocalDB
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. The local AI (optional): install Ollama from https://ollama.com/download, then
ollama pull llama3.2:3b
ollama pull nomic-embed-text

# 4. Run
python main.py
```

**Linux or macOS:**

```bash
python3 --version                 # 3.11 or newer
cd Own_LocalDB
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
curl -fsSL https://ollama.com/install.sh | sh      # Linux. On macOS download Ollama from ollama.com
ollama pull llama3.2:3b && ollama pull nomic-embed-text
python main.py
```

Open http://127.0.0.1:8000/ui. API documentation is at http://127.0.0.1:8000/docs.

---

## D. Put the project on GitHub so the one-liner works

1. Create a **public** repository named `Own_LocalDB` on github.com (a public repo is needed so `irm` can read the file without a login).
2. In the project folder:
   ```powershell
   git init
   git add .
   git commit -m "Own_LocalDB"
   git branch -M main
   git remote add origin https://github.com/YOUR_GITHUB_USER/Own_LocalDB.git
   git push -u origin main
   ```
   The included `.gitignore` already keeps your databases, accounts, `.xdb_secret`, exports and `.venv` out of the upload. Check `git status` shows no `users.db` or `data/` before you push.
3. Open `install.ps1` on GitHub, press **Raw**, and copy that address. It is the address in the one-liner.
4. In `install.ps1`, change `YOUR_GITHUB_USER` in the default download address to your user name, commit and push again. (Or leave it and tell people to set `XDB_ZIP_URL`.)
5. Test on a clean Windows user account or a virtual machine before you share it.

Private repository? `irm` cannot read it. Share the zip and use `-FromZip` instead.

---

## E. Settings (environment variables)

All optional. Set them before starting, for example `$env:XDB_AI_MODEL = "llama3.2:3b"; python main.py`.

| Variable | Default | What it does |
|---|---|---|
| `XDB_HOME` | the project folder | One folder for all state (databases, accounts, exports) |
| `XDB_SECRET_KEY` | random, stored in `.xdb_secret` | Signs login tokens (32+ characters) |
| `XDB_TOKEN_MINUTES` | 60 | How long a login lasts |
| `XDB_HOST` / `PORT` or `XDB_PORT` | `127.0.0.1` / `8000` | Where the server listens. `XDB_HOST=0.0.0.0` lets other devices on your network connect. |
| `XDB_CORS_ORIGINS` | common localhost ports | Websites allowed to call the API from a browser (comma separated, or `*`) |
| `XDB_ENV` | not set | `production` turns off `/docs` and the `/apps` route |
| `XDB_ALLOW_REGISTER` | `true` | `false` stops public sign-up |
| `XDB_AI_PROVIDER` | `ollama` | `ollama` or `anthropic` |
| `XDB_AI_MODEL` | `llama3.2:3b` | Model name |
| `XDB_OLLAMA_URL` | `http://localhost:11434` | Where Ollama runs |
| `XDB_AI_TIMEOUT` | 180 (Ollama) | Seconds to wait for an AI answer |
| `XDB_AI_KEY` or `ANTHROPIC_API_KEY` | not set | Use online Claude instead of Ollama |
| `XDB_AI_SHARE_DATA` | `no` | `yes` lets an online AI see row text (never needed with Ollama) |
| `XDB_EMBED_PROVIDER` / `XDB_EMBED_MODEL` | `auto` / `nomic-embed-text` | Search by meaning |
| `XDB_AI_COLUMN_MAX_ROWS` | 500 | Rows per AI-column run |

## F. Where your data lives

```
Own_LocalDB\
  data\<username>\*.json       your databases (one file each)
  Downloads\<username>\        exports, imports and App Builder apps
  users.db                     accounts (passwords are hashed)
  .xdb_secret                  the login-signing secret. Keep it private.
  .venv\                       the private Python environment
```

Back up `data\`, `users.db` and `.xdb_secret` to keep everything. Never share them.

## G. Test everything

```powershell
cd $HOME\Own_LocalDB
.\.venv\Scripts\Activate.ps1
python -m pytest -q
```

Expected: **652 passed** (a test or two are skipped on Windows or without Node.js; that is normal). It takes about 2 minutes and does not need Ollama: the AI tests use a stand-in AI.

## H. Troubleshooting

| Problem | Fix |
|---|---|
| `irm` says the file is not found (404) | The GitHub user, repository or branch in the address is wrong, or the repository is private. |
| "This copy of the installer still has the placeholder YOUR_GITHUB_USER" | See section D step 4, or use `-FromZip`. |
| Python was installed but the installer cannot find it | Close PowerShell, open a new one, run the installer again. |
| `python` opens the Microsoft Store | Windows has a placeholder. Install Python from python.org, or turn off "App execution aliases" for python in Settings. |
| `pip install` fails | Check internet, then run the installer again. Behind a company proxy set `$env:HTTPS_PROXY`. |
| "Address already in use" / port 8000 busy | Another copy is running (close its window) or start on another port: `$env:PORT = "8001"; python main.py`. |
| **AI does not answer** / "AI is not available" | 1) Open `http://localhost:11434` in a browser: it should say "Ollama is running". If not, start the Ollama app or run `ollama serve`. 2) Run `ollama list`: `llama3.2:3b` must be there; if not, `ollama pull llama3.2:3b`. 3) In the web app press **AI status** at the bottom right. |
| The AI is slow | A CPU laptop needs 10 to 60 seconds for an answer. That is normal. Close other heavy programs. A smaller `XDB_AI_TIMEOUT` only makes it give up sooner. |
| The AI gives a wrong query | The 3B model is small. Rephrase, name the table, or try again. Nothing runs without your approval (design, AI column) or it is read-only (chat). |
| Browser shows the old screen after an update | Press **Ctrl+F5**. |
| Antivirus blocks `.venv` or the installer | Allow the install folder, or use the manual install (section C). |

## I. Uninstall

1. Close the Own_LocalDB window.
2. **Back up first if you want your data:** copy `data\`, `users.db` and `.xdb_secret` somewhere safe.
3. Delete the folder `%USERPROFILE%\Own_LocalDB` and the Desktop shortcut.
4. Ollama and Python are separate programs: remove them from **Settings, Apps** if you no longer want them. Ollama's models are in `%USERPROFILE%\.ollama`.
