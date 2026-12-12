"""Login, registration, 'who am I' and admin endpoints."""
import os

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from . import security, users
from .models import get_db
from .schemas import RoleChange, TokenResponse, UserCreate, UserLogin

router = APIRouter()
auth_scheme = HTTPBearer()


def _raise(e):
    raise HTTPException(status_code=e.status, detail=e.message)


@router.post("/register", status_code=201)
def register(user: UserCreate, db: Session = Depends(get_db)):
    if os.environ.get("XDB_ALLOW_REGISTER", "true").strip().lower() in ("0", "false", "no", "off"):
        raise HTTPException(status_code=403, detail="Registration is closed on this server. "
                                                    "Ask the owner to create your account (python -m xdb.admin add-user).")
    try:
        created = users.create_user(db, user.username, user.password)
    except users.UserError as e:
        _raise(e)
    message = "User registered successfully!"
    if created.role == "admin":
        message += " You are the first user, so you are the admin."
    return {"message": message, "role": created.role}


@router.post("/login", response_model=TokenResponse)
def login(user: UserLogin, db: Session = Depends(get_db)):
    guard = security.login_guard
    wait = guard.seconds_locked(user.username)
    if wait:
        raise HTTPException(status_code=429, detail=f"Too many failed attempts. Try again in {wait} seconds.")
    db_user = users.find_user(db, user.username)
    if db_user and security.verify_password(user.password, db_user.password):
        guard.succeeded(user.username)
        return {"token": security.create_token(db_user.username, db_user.role),
                "username": db_user.username, "role": db_user.role}
    guard.failed(user.username)
    raise HTTPException(status_code=401, detail="Invalid username or password")


def user_from_token(token, db):
    """The logged-in user. The role is read from the database each time, so a role change or a
    deleted account takes effect immediately, even with a token that has not expired yet."""
    try:
        decoded = security.decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token has expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = users.find_user(db, decoded["username"])
    if not user:
        raise HTTPException(status_code=401, detail="This account no longer exists")
    return user


def current_user(authorization: HTTPAuthorizationCredentials = Depends(auth_scheme), db: Session = Depends(get_db)):
    return user_from_token(authorization.credentials, db)


class Principal:
    """Who is calling the data API: a logged-in user, or a project key (limited to one database)."""
    def __init__(self, username, role, key_db=None, key_access=None):
        self.username, self.role = username, role
        self.key_db, self.key_access = key_db, key_access


optional_bearer = HTTPBearer(auto_error=False)


def principal(creds: HTTPAuthorizationCredentials = Depends(optional_bearer), x_api_key: str = Header(None),
              db: Session = Depends(get_db)):
    """Accepts a login token, or a project key in 'X-API-Key' (or as 'Authorization: Bearer xdb_...')."""
    from . import apikeys
    key = x_api_key or (creds.credentials if creds and apikeys.looks_like_key(creds.credentials) else None)
    if key:
        rec = apikeys.find_active(db, key)
        owner = users.find_user(db, rec.username) if rec else None
        if not rec or not owner:
            raise HTTPException(status_code=401, detail="Invalid or revoked project key")
        role = "viewer" if rec.access == "read" else owner.role      # a read key can never change data
        return Principal(owner.username, role, rec.database, rec.access)
    if not creds:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = user_from_token(creds.credentials, db)
    return Principal(user.username, user.role)


def require_admin(user=Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.get("/me")
def me(user=Depends(current_user)):
    return {"username": user.username, "role": user.role}


@router.get("/protected")
def protected(user=Depends(current_user)):
    return {"message": f"Welcome {user.username}, your role is {user.role}!"}


@router.get("/admin/users")
def admin_list_users(_: object = Depends(require_admin), db: Session = Depends(get_db)):
    return users.list_users(db)


@router.put("/admin/users/{username}/role")
def admin_set_role(username: str, change: RoleChange, _: object = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        user = users.set_role(db, username, change.role)
    except users.UserError as e:
        _raise(e)
    return {"username": user.username, "role": user.role}


@router.delete("/admin/users/{username}")
def admin_delete_user(username: str, _: object = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        users.delete_user(db, username)
    except users.UserError as e:
        _raise(e)
    return {"message": f"User '{username}' deleted. Their data folder was kept."}
