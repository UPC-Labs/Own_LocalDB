"""The user table (SQLite via SQLAlchemy) used for login."""
from sqlalchemy import Boolean, Column, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .. import paths

# Default: users.db in the folder you start from. With XDB_HOME set it lives in that folder.
DATABASE_URL = f"sqlite:///{paths.users_db_path()}" if paths.home() else "sqlite:///./users.db"

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    password = Column(String)
    role = Column(String, default="user")


class ApiKey(Base):
    """A project key: lets one app use one database without a password. Only a hash of the key is stored."""
    __tablename__ = "api_keys"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, index=True)       # the owner
    name = Column(String)                       # a label, e.g. "my react app"
    database = Column(String)                   # the one database this key can reach
    access = Column(String, default="write")    # read or write
    prefix = Column(String)                     # first characters, so the owner can recognise it
    key_hash = Column(String, unique=True, index=True)
    revoked = Column(Boolean, default=False)
    created = Column(String)


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
