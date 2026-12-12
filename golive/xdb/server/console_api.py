"""One live console per (user, mode) for the web app: it remembers the open database, a running
transaction and a waiting AI suggestion, exactly like the terminal console."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..core.session import Session
from ..errors import XdbError
from .data_api import LOCK
from .routes import current_user

router = APIRouter(prefix="/api")

consoles = {}      # (username, mode) -> Session


class ConsoleCommand(BaseModel):
    mode: str = "sql"
    command: str = ""


@router.post("/console")
def console(body: ConsoleCommand, user=Depends(current_user)):
    if body.mode not in ("sql", "nosql"):
        raise HTTPException(status_code=400, detail="mode must be 'sql' or 'nosql'.")
    if len(body.command) > 20000:
        raise HTTPException(status_code=400, detail="That command is too long.")
    key = (user.username, body.mode)
    with LOCK:
        s = consoles.get(key)
        if s is None:
            s = consoles[key] = Session.for_user(body.mode, user.username, user.role)
        s.role = user.role                   # a role change applies at once
        output = ""
        try:
            s.refresh()                      # pick up changes made by the terminal console or the REST API
        except XdbError as e:
            output = str(e)
        if body.command.strip() and not output:
            output = s.execute(body.command)
        return {"output": output, "database": s.name, "in_transaction": s.in_tx,
                "waiting_for_confirmation": s.assistant.pending is not None}
