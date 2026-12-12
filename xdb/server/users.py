"""User accounts: rules for names, passwords and roles. Used by the web routes and by xdb.admin."""
import re

from sqlalchemy import func

from ..core.permissions import ROLES
from . import security
from .models import ApiKey, User

USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")


class UserError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def find_user(db, username):
    """Usernames are not case sensitive: 'Ram' and 'ram' are the same person."""
    return db.query(User).filter(func.lower(User.username) == str(username).lower()).first()


def check_password_rules(password):
    if len(password) < security.MIN_PASSWORD_LENGTH:
        raise UserError(400, f"Password must be at least {security.MIN_PASSWORD_LENGTH} characters.")
    if len(password.encode()) > security.MAX_PASSWORD_BYTES:
        raise UserError(400, f"Password must be at most {security.MAX_PASSWORD_BYTES} bytes.")


def create_user(db, username, password):
    """The very first account becomes the admin; everyone after is a normal user."""
    if not USERNAME_RE.match(username):
        raise UserError(400, "Username must be 3-32 characters: letters, numbers, - and _ only.")
    check_password_rules(password)
    if find_user(db, username):
        raise UserError(400, "Username already exists")
    role = "admin" if db.query(User).count() == 0 else "user"
    user = User(username=username, password=security.hash_password(password), role=role)
    db.add(user)
    db.commit()
    return user


def _admin_count(db):
    return db.query(User).filter(User.role == "admin").count()


def set_role(db, username, role):
    if role not in ROLES:
        raise UserError(400, f"Role must be one of: {', '.join(ROLES)}.")
    user = find_user(db, username)
    if not user:
        raise UserError(404, "User not found")
    if user.role == "admin" and role != "admin" and _admin_count(db) <= 1:
        raise UserError(400, "Cannot remove the last admin. Make someone else an admin first.")
    user.role = role
    db.commit()
    return user


def delete_user(db, username):
    """Removes the account. Their data folder is left on disk so nothing is lost by accident."""
    user = find_user(db, username)
    if not user:
        raise UserError(404, "User not found")
    if user.role == "admin" and _admin_count(db) <= 1:
        raise UserError(400, "Cannot delete the last admin.")
    db.query(ApiKey).filter(func.lower(ApiKey.username) == user.username.lower()).delete(synchronize_session=False)
    db.delete(user)
    db.commit()


def reset_password(db, username, new_password):
    check_password_rules(new_password)
    user = find_user(db, username)
    if not user:
        raise UserError(404, "User not found")
    user.password = security.hash_password(new_password)
    db.commit()


def list_users(db):
    return [{"username": u.username, "role": u.role} for u in db.query(User).order_by(User.id)]
