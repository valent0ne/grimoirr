"""SQLAlchemy 2.0 engine and session helpers for SQLite WAL mode."""

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Base declarative class for all ORM tables."""


def create_sqlite_engine(db_path: Path) -> Engine:
    """Create a SQLite engine configured with WAL mode and foreign keys."""
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
        url: str | URL = URL.create("sqlite", database=str(db_path))
    else:
        url = "sqlite:///:memory:"

    engine = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if str(db_path) != ":memory:":
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a configured SQLAlchemy sessionmaker."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create database tables and ensure unique indexes exist on upgraded databases."""
    from grimoirr.db import tables as _tables  # noqa: F401

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_owned_volumes_series_filename "
            "ON owned_volumes (series_id, filename)"
        )
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_series_media_folder "
            "ON series (media_type, folder_name)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_blocklist_release_title "
            "ON blocklist (release_title)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_import_history_imported_at "
            "ON import_history (imported_at)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_blocklist_created_at "
            "ON blocklist (created_at)"
        )
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(series)").fetchall()}
        migrations = {
            "cover_url": "VARCHAR(1000)",
            "synopsis": "TEXT",
            "authors": "VARCHAR(300)",
            "publisher": "VARCHAR(120)",
            "start_year": "INTEGER",
            "end_year": "INTEGER",
            "publication_status": "VARCHAR(40)",
            "genres": "VARCHAR(300)",
        }
        for col_name, col_type in migrations.items():
            if col_name not in cols:
                conn.exec_driver_sql(f"ALTER TABLE series ADD COLUMN {col_name} {col_type}")
        profile_cols = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(quality_profiles)").fetchall()
        }
        if "singles_policy" not in profile_cols:
            conn.exec_driver_sql(
                "ALTER TABLE quality_profiles "
                "ADD COLUMN singles_policy VARCHAR(16) NOT NULL DEFAULT 'off'"
            )
            conn.exec_driver_sql(
                "UPDATE quality_profiles SET singles_policy = "
                "CASE WHEN allow_singles THEN 'manual' ELSE 'off' END"
            )
        blocklist_cols = {
            row[1] for row in conn.exec_driver_sql("PRAGMA table_info(blocklist)").fetchall()
        }
        if "normalized_title" not in blocklist_cols:
            conn.exec_driver_sql(
                "ALTER TABLE blocklist ADD COLUMN normalized_title VARCHAR(500) NOT NULL DEFAULT ''"
            )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_blocklist_normalized_title "
            "ON blocklist (normalized_title)"
        )
        rows = conn.exec_driver_sql(
            "SELECT id, release_title FROM blocklist WHERE normalized_title = ''"
        ).fetchall()
        if rows:
            from grimoirr.db.repository import normalize_release_title

            for row_id, rel_title in rows:
                conn.execute(
                    text("UPDATE blocklist SET normalized_title = :norm WHERE id = :id"),
                    {"norm": normalize_release_title(rel_title or ""), "id": row_id},
                )
