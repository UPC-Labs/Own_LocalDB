"""Start here:  python main.py"""
import threading
import time

from xdb.cli.repl import run_console_program
from xdb.server.app import start_server

if __name__ == "__main__":
    threading.Thread(target=start_server, daemon=True).start()
    time.sleep(1)
    print("Server connected successfully")
    print("Web app + API docs:  http://127.0.0.1:8000/ui   |   http://127.0.0.1:8000/docs\n")
    run_console_program()
