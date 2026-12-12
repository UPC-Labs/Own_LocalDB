"""Create, list and revoke project keys. Needs a normal login token: a project key cannot manage keys."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from . import apikeys
from .models import get_db
from .routes import current_user
from .users import UserError

router = APIRouter(prefix="/api/keys")


class NewKey(BaseModel):
    name: str = ""
    database: str
    access: str = "write"


def _raise(e):
    raise HTTPException(status_code=e.status, detail=e.message)


@router.post("", status_code=201)
def create(body: NewKey, user=Depends(current_user), db: Session = Depends(get_db)):
    try:
        rec, key = apikeys.create_key(db, user.username, body.name, body.database, body.access)
    except UserError as e:
        _raise(e)
    return {**apikeys.describe(rec), "key": key,
            "warning": "Copy this key now. It cannot be shown again."}


@router.get("")
def list_all(user=Depends(current_user), db: Session = Depends(get_db)):
    return apikeys.list_keys(db, user.username)


@router.delete("/{key_id}")
def revoke(key_id: int, user=Depends(current_user), db: Session = Depends(get_db)):
    try:
        apikeys.revoke(db, user.username, key_id)
    except UserError as e:
        _raise(e)
    return {"message": f"Key {key_id} revoked. Apps using it can no longer connect."}
