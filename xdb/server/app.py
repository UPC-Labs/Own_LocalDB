"""Builds the FastAPI app and can start it."""
import os

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import console_api, data_api, keys_api
from .models import init_db
from .routes import router

# XDB_HOST=0.0.0.0 lets a phone on your Wi-Fi reach the server (anyone on that network could then try to log in).
HOST = os.environ.get("XDB_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT") or os.environ.get("XDB_PORT") or 8000)      # hosting services set PORT


def is_production():
    return os.environ.get("XDB_ENV", "").strip().lower() == "production"


# Local development: websites on these addresses may call the API from the browser (React dev servers etc.).
# With XDB_ENV=production only the origins in XDB_CORS_ORIGINS are allowed.
# Add more with the environment variable XDB_CORS_ORIGINS (comma separated, or * for any).
DEFAULT_ORIGINS = [f"http://{h}:{p}" for h in ("localhost", "127.0.0.1") for p in (3000, 3001, 4200, 5173, 5500, 8000, 8080)]


def cors_origins():
    extra = [o.strip() for o in os.environ.get("XDB_CORS_ORIGINS", "").split(",") if o.strip()]
    if "*" in extra:
        return ["*"]
    return extra if is_production() else DEFAULT_ORIGINS + extra       # a live server trusts only the sites you list


def create_app():
    # In production the interactive docs are switched off (they list every endpoint to strangers).
    docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if is_production() else {}
    app = FastAPI(title="Own_LocalDB", description="Login, databases, tables and rows. Click Authorize and paste the token from /login.", **docs)
    app.add_middleware(CORSMiddleware, allow_origins=cors_origins(), allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type", "X-API-Key"], allow_credentials=False)
    os.makedirs("static", exist_ok=True)
    app.mount("/static", StaticFiles(directory="static"), name="static")
    console_api.consoles.clear()

    @app.get("/health", include_in_schema=False)
    def health():
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/ui")

    @app.get("/ui", include_in_schema=False)
    def web_app():
        path = os.path.join("static", "ui.html")
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="static/ui.html is missing.")
        return FileResponse(path, media_type="text/html")

    @app.get("/apps/{owner}/{name}", include_in_schema=False)
    def app_slash(owner: str, name: str):
        return RedirectResponse(f"/apps/{owner}/{name}/")

    @app.get("/apps/{owner}/{name}/{filename:path}", include_in_schema=False)
    def built_app(owner: str, name: str, filename: str = ""):
        """Open an app made by the App Builder (local use only: its config.js holds a project key)."""
        from ..core.session import USERNAME_RE
        from ..ai.appbuilder import NAME_RE as APP_RE
        from .. import paths
        filename = filename or "index.html"
        if is_production() or not USERNAME_RE.match(owner) or not APP_RE.match(name) or filename not in ("index.html", "config.js"):
            raise HTTPException(status_code=404, detail="Not found.")
        path = os.path.join(paths.files_root(), owner.lower(), "apps", name, filename)
        if not os.path.isfile(path):
            raise HTTPException(status_code=404, detail="Not found.")
        return FileResponse(path, media_type="text/html" if filename.endswith(".html") else "application/javascript",
                            headers={"Cache-Control": "no-store"})

    app.include_router(router)
    app.include_router(data_api.router)
    app.include_router(keys_api.router)
    app.include_router(console_api.router)
    init_db()
    return app


app = create_app()


def start_server():
    uvicorn.run("xdb.server.app:app", host=HOST, port=PORT, log_level="error", access_log=False)
