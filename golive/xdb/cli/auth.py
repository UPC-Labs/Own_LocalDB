"""The login / register menu shown in the console."""
import getpass
import webbrowser

import requests

AUTH_SERVER = "http://127.0.0.1:8000"
GUIDE_URL = f"{AUTH_SERVER}/static/SQL_NoSQL_Command_Guide.docx"


def _detail(response):
    try:
        return response.json().get("detail", response.text)
    except ValueError:
        return response.text


def _ask_password(prompt):
    try:
        return getpass.getpass(prompt)
    except (EOFError, KeyboardInterrupt):
        raise
    except Exception:
        return input(prompt)


def authenticate():
    """Returns {"token", "username", "role"} after a successful login, or None if the user exits."""
    while True:
        print("\n1. Login\n2. Register\n3. Exit")
        choice = input("Choose an option: ").strip()

        if choice == "1":
            username = input("Username: ").strip()
            password = _ask_password("Password: ").strip()
            response = requests.post(f"{AUTH_SERVER}/login", json={"username": username, "password": password})
            if response.status_code == 200:
                data = response.json()
                print(f"Login successful! Signed in as {data['username']} ({data['role']}).")
                print("\nDownload the SQL/NoSQL Command Guide:")
                print(f"  {GUIDE_URL}\n")
                webbrowser.open(GUIDE_URL)
                return data
            print(f"Login failed: {_detail(response)}")
        elif choice == "2":
            username = input("Choose a username (3-32 letters, numbers, - or _): ").strip()
            password = _ask_password("Choose a password (8+ characters): ").strip()
            response = requests.post(f"{AUTH_SERVER}/register", json={"username": username, "password": password})
            if response.status_code == 201:
                print(response.json().get("message", "Registration successful!") + " You can now log in.")
            else:
                print(f"Registration failed: {_detail(response)}")
        elif choice == "3":
            return None
        else:
            print("Invalid option. Try again.")


def still_logged_in(auth, session):
    """Checked before every command: the login must still be valid, and the role is refreshed."""
    try:
        response = requests.get(f"{AUTH_SERVER}/me", headers={"Authorization": f"Bearer {auth['token']}"}, timeout=5)
    except requests.RequestException:
        print("Cannot reach the login server. Please log in again.")
        return False
    if response.status_code != 200:
        print(f"Your login is no longer valid ({_detail(response)}). Please log in again.")
        return False
    session.role = response.json()["role"]
    return True
