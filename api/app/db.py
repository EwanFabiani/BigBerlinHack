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
# newer columns were added need idempotent backfills.
_PG_COLUMN_MIGRATIONS = [
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS name VARCHAR(255) NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS story TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS target_customers TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS \"values\" TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS dimensions TEXT NOT NULL DEFAULT '{}'",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS brand_dna_json TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS anchors_json TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE company_brands ADD COLUMN IF NOT EXISTS version INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE company_passwords ADD COLUMN IF NOT EXISTS two_factor_destination VARCHAR(255) NOT NULL DEFAULT ''",
]

_SQLITE_COLUMN_MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "company_brands": [
        ("name", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ("story", "TEXT NOT NULL DEFAULT ''"),
        ("target_customers", "TEXT NOT NULL DEFAULT ''"),
        ("values", "TEXT NOT NULL DEFAULT ''"),
        ("dimensions", "TEXT NOT NULL DEFAULT '{}'"),
        ("brand_dna_json", "TEXT NOT NULL DEFAULT ''"),
        ("anchors_json", "TEXT NOT NULL DEFAULT ''"),
        ("version", "INTEGER NOT NULL DEFAULT 1"),
    ],
    "company_passwords": [
        ("two_factor_destination", "VARCHAR(255) NOT NULL DEFAULT ''"),
    ],
}


def _migrate_existing_tables() -> None:
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for statement in _PG_COLUMN_MIGRATIONS:
                conn.execute(text(statement))
        return

    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            for table_name, columns in _SQLITE_COLUMN_MIGRATIONS.items():
                existing_rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
                if not existing_rows:
                    continue
                existing_cols = {row[1] for row in existing_rows}
                for col_name, col_def in columns:
                    if col_name not in existing_cols:
                        conn.execute(
                            text(f'ALTER TABLE {table_name} ADD COLUMN "{col_name}" {col_def}')
                        )


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
