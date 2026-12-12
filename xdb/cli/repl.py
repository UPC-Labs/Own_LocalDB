"""The interactive console: log in, pick a mode, then type commands."""
from ..core import Session
from .auth import authenticate, still_logged_in


def run_repl(session, prompt="db> ", guard=None):
    """Returns 'exit' to quit the program, or 'logout' / 'expired' to go back to the login menu."""
    print("Type 'exit' (or 'veliye') to quit, 'logout' to switch user.")
    while True:
        command = input(prompt).strip()
        if guard is not None and not guard():
            _drop_transaction(session)
            return "expired"
        if command.lower() in ("exit", "veliye", "veliyeru", "logout"):
            _drop_transaction(session)
            return "logout" if command.lower() == "logout" else "exit"
        output = session.execute(command)
        if output:
            print(output)


def _drop_transaction(session):
    if session.in_tx:
        session.discard_transaction()
        print("The open transaction was rolled back (nothing was saved from it).")


def choose_mode():
    print("\nChoose your database format:")
    print("1. SQL")
    print("2. NoSQL")
    choice = input("Enter 1 or 2: ").strip()
    if choice == "1":
        print("You selected SQL database.")
        return "sql"
    if choice == "2":
        print("You selected NoSQL database.")
        return "nosql"
    print("Invalid choice.")
    return None


def run_console_program():
    while True:
        auth = authenticate()
        if not auth:
            print("Authentication required. Exiting.")
            return
        mode = choose_mode()
        if mode is None:
            continue
        session = Session.for_user(mode, auth["username"], auth["role"])
        print(f"Your databases are private to you: data/{session.username}/ "
              f"(exports and imports use Downloads/{session.username}/).")
        if auth["role"] == "viewer":
            print("Your account is read-only: you can look at data and export it, but not change it.")
        if run_repl(session, guard=lambda: still_logged_in(auth, session)) == "exit":
            return
