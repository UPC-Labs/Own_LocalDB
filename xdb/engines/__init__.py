"""One engine per database mode. Each exposes execute(session, command)."""
from . import nosql, sql


def get_engine(mode):
    return sql if mode == "sql" else nosql


__all__ = ["get_engine", "sql", "nosql"]
