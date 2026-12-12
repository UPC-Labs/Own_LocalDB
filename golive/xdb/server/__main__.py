"""Production entry point:  python -m xdb.server   (no console, just the web server)."""
import os

import uvicorn

from .app import HOST, PORT


def main():
    uvicorn.run("xdb.server.app:app", host=HOST, port=PORT, log_level="info", proxy_headers=True,
                forwarded_allow_ips=os.environ.get("XDB_FORWARDED_IPS", "127.0.0.1"))


if __name__ == "__main__":
    main()
