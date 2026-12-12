"""Reads the web app's files so tests can check them. The web app is static/ui.html plus static/app.css and static/js/*.js."""
import glob
import os

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "static")


def ui_html():
    return open(os.path.join(ROOT, "ui.html"), encoding="utf-8").read()


def all_ui():
    parts = []
    for f in sorted(glob.glob(os.path.join(ROOT, "js", "*.js"))):
        parts.append(open(f, encoding="utf-8").read())
    return "\n".join(parts)
