"""Request and response shapes for the API."""
from pydantic import BaseModel


class UserCreate(BaseModel):
    username: str
    password: str


class UserLogin(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    token: str
    username: str = ""
    role: str = "user"


class RoleChange(BaseModel):
    role: str
