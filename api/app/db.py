from collections.abc import Generator
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine
from app.config import get_settings

settings = get_settings()

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args=connect_args,
)


def init_db() -> None:
    import app.models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    _migrate_existing_tables()


# create_all() never alters tables that already exist, so databases created before
# the brand story fields were added need these columns backfilled. Idempotent.
_BRAND_COLUMN_MIGRATIONS = [
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS name VARCHAR(255) NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS story TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS target_customers TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS \"values\" TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS dimensions TEXT NOT NULL DEFAULT '{}'",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1",
]


def _migrate_existing_tables() -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        for statement in _BRAND_COLUMN_MIGRATIONS:
            conn.execute(text(statement))


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
