import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.config import load_env_file

load_env_file()

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "transitops.db"
DATABASE_URL = os.environ.get("TRANSITOPS_DATABASE_URL", f"sqlite:///{DB_PATH}")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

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


def ensure_schema_columns():
    """Safely add new columns to existing SQLite tables without losing existing data."""
    migrations = {
        "users": [
            ("full_name", "VARCHAR"),
            ("is_active", "INTEGER DEFAULT 1"),
            ("created_at", "DATETIME"),
        ],
        "vehicles": [
            ("odometer", "FLOAT DEFAULT 0.0"),
            ("acquisition_cost", "FLOAT DEFAULT 0.0"),
        ],
        "drivers": [
            ("license_category", "VARCHAR DEFAULT 'Commercial'"),
            ("safety_score", "FLOAT DEFAULT 100.0"),
            ("incident_count", "INTEGER DEFAULT 0"),
            ("safety_notes", "VARCHAR"),
            ("created_at", "DATETIME"),
        ],
        "trips": [
            ("cargo_weight", "FLOAT DEFAULT 0.0"),
            ("scheduled_start", "DATETIME"),
            ("scheduled_end", "DATETIME"),
            ("actual_distance", "FLOAT"),
            ("start_odometer", "FLOAT"),
            ("end_odometer", "FLOAT"),
            ("fuel_used", "FLOAT"),
            ("toll_cost", "FLOAT DEFAULT 0.0"),
            ("revenue", "FLOAT DEFAULT 0.0"),
            ("notes", "VARCHAR"),
            ("created_at", "DATETIME"),
        ],
        "maintenance": [
            ("service_type", "VARCHAR DEFAULT 'Routine Service'"),
            ("created_at", "DATETIME"),
        ],
        "fuel": [
            ("trip_id", "INTEGER"),
            ("odometer", "FLOAT"),
            ("station", "VARCHAR"),
            ("created_at", "DATETIME"),
        ],
        "expenses": [
            ("vehicle_id", "INTEGER"),
            ("trip_id", "INTEGER"),
            ("source_type", "VARCHAR DEFAULT 'manual'"),
            ("source_id", "INTEGER"),
        ],
    }

    with engine.begin() as conn:
        for table, columns in migrations.items():
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            if not existing:
                continue
            for col_name, col_def in columns:
                if col_name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                    )
