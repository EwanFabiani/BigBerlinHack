from collections.abc import Generator
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings

settings = get_settings()

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args=connect_args,
)


def _ensure_employee_2fa_columns() -> None:
    """Add phone_number and phone_verified_at cleanly to pre-existing DBs."""
    try:
        inspector = inspect(engine)
        if "employees" not in inspector.get_table_names():
            return
        cols = {c["name"] for c in inspector.get_columns("employees")}
    except SQLAlchemyError:
        return

    with engine.begin() as conn:
        if "phone_number" not in cols:
            conn.execute(text("ALTER TABLE employees ADD COLUMN phone_number VARCHAR(32)"))
        if "phone_verified_at" not in cols:
            if settings.database_url.startswith("postgresql"):
                conn.execute(
                    text("ALTER TABLE employees ADD COLUMN phone_verified_at TIMESTAMPTZ")
                )
            else:
                conn.execute(
                    text("ALTER TABLE employees ADD COLUMN phone_verified_at TIMESTAMP")
                )


def init_db() -> None:
    import app.models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    _ensure_employee_2fa_columns()
    try:
        Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    except OSError:
        pass


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
