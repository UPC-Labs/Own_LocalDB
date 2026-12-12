"""Runs the JavaScript client's own tests (clients/js/test) against a real, temporary server. Skipped without Node 18+."""
import os
import shutil
import socket
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_js_client_against_live_server(tmp_path):
    import urllib.request, json
    port = free_port()
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8", XDB_EMBED_PROVIDER="builtin")
    server = subprocess.Popen(
        [sys.executable, "-c", f"import uvicorn; uvicorn.run('xdb.server.app:app', host='127.0.0.1', port={port}, log_level='error')"],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/docs", timeout=1)
                break
            except Exception:
                time.sleep(0.25)
        else:
            pytest.fail("server did not start")
        req = urllib.request.Request(base + "/register", data=json.dumps({"username": "jsuser", "password": "password123"}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        run = subprocess.run([NODE, os.path.join(ROOT, "clients", "js", "test", "client.test.mjs")], capture_output=True,
                             encoding="utf-8", timeout=120,
                             env=dict(os.environ, XDB_URL=base, XDB_USER="jsuser", XDB_PASS="password123"))
        assert run.returncode == 0, run.stdout + run.stderr
        assert "groups passed" in run.stdout
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
