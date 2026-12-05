import os
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.config import load_env_file

load_env_file()

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "transitops.db"


def normalize_database_url(raw_url: str | None) -> str:
    url = (raw_url or "").strip()
    if not url:
        return f"sqlite:///{DB_PATH}"
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


DATABASE_URL = normalize_database_url(os.environ.get("TRANSITOPS_DATABASE_URL"))
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine_kwargs = {"pool_pre_ping": True}
if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **engine_kwargs)

if IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_columns(target_engine=None):
    """Safely add new columns to existing tables across SQLite and PostgreSQL without losing data."""
    target = target_engine or engine
    is_sqlite = str(target.url).startswith("sqlite")
    datetime_type = "DATETIME" if is_sqlite else "TIMESTAMP"
    float_type = "FLOAT" if is_sqlite else "DOUBLE PRECISION"

    migrations = {
        "users": [
            ("full_name", "VARCHAR"),
            ("is_active", "INTEGER DEFAULT 1"),
            ("created_at", datetime_type),
        ],
        "vehicles": [
            ("odometer", f"{float_type} DEFAULT 0.0"),
            ("acquisition_cost", f"{float_type} DEFAULT 0.0"),
        ],
        "drivers": [
            ("license_category", "VARCHAR DEFAULT 'Commercial'"),
            ("safety_score", f"{float_type} DEFAULT 100.0"),
            ("incident_count", "INTEGER DEFAULT 0"),
            ("safety_notes", "VARCHAR"),
            ("created_at", datetime_type),
        ],
        "trips": [
            ("cargo_weight", f"{float_type} DEFAULT 0.0"),
            ("scheduled_start", datetime_type),
            ("scheduled_end", datetime_type),
            ("actual_distance", float_type),
            ("start_odometer", float_type),
            ("end_odometer", float_type),
            ("fuel_used", float_type),
            ("toll_cost", f"{float_type} DEFAULT 0.0"),
            ("revenue", f"{float_type} DEFAULT 0.0"),
            ("notes", "VARCHAR"),
            ("created_at", datetime_type),
        ],
        "maintenance": [
            ("service_type", "VARCHAR DEFAULT 'Routine Service'"),
            ("created_at", datetime_type),
        ],
        "fuel": [
            ("trip_id", "INTEGER"),
            ("odometer", float_type),
            ("station", "VARCHAR"),
            ("created_at", datetime_type),
        ],
        "expenses": [
            ("vehicle_id", "INTEGER"),
            ("trip_id", "INTEGER"),
            ("source_type", "VARCHAR DEFAULT 'manual'"),
            ("source_id", "INTEGER"),
        ],
    }

    inspector = inspect(target)
    existing_tables = set(inspector.get_table_names())
    with target.begin() as conn:
        for table, columns in migrations.items():
            if table not in existing_tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            for col_name, col_def in columns:
                if col_name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                    )
