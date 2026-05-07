from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from models import Base
import os

_engine = None


def get_engine(db_path: str = None):
    global _engine
    if _engine is None:
        if db_path is None:
            db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vr_manager.db")
        _engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(_engine, "connect")
        def _set_wal(dbapi_conn, conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

        Base.metadata.create_all(_engine)
    return _engine


def get_session() -> Session:
    return Session(get_engine())
