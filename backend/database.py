import sqlite3

from pathlib import Path
from contextlib import closing
from flask import current_app


def get_db_connection():

    database_path = current_app.config["DATABASE_PATH"]

    connection = sqlite3.connect(database_path)

    connection.row_factory = sqlite3.Row

    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def initialize_database():

    database_path = Path(
        current_app.config["DATABASE_PATH"]
    )

    database_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with closing(get_db_connection()) as connection:

        # Serialize schema checks and ALTER statements across starting workers.
        connection.execute("BEGIN IMMEDIATE")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP
                    DEFAULT CURRENT_TIMESTAMP
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS uploaded_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                uploaded_at TIMESTAMP
                    DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id)
                    REFERENCES users(id)
            )
        """)

        # Preserve existing installations while adding reversible dataset removal.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(uploaded_files)")}
        if "archived_at" not in columns:
            connection.execute("ALTER TABLE uploaded_files ADD COLUMN archived_at TIMESTAMP")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS dataset_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                detail TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (file_id) REFERENCES uploaded_files(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS idx_dataset_events_owner ON dataset_events(user_id, id DESC)")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS experiments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                result_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (file_id) REFERENCES uploaded_files(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)
        experiment_columns = {row["name"] for row in connection.execute("PRAGMA table_info(experiments)")}
        if "model_name" not in experiment_columns:
            connection.execute("ALTER TABLE experiments ADD COLUMN model_name TEXT")
        if "model_sha256" not in experiment_columns:
            connection.execute("ALTER TABLE experiments ADD COLUMN model_sha256 TEXT")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS training_leases (
                slot INTEGER PRIMARY KEY CHECK (slot = 1),
                owner_token TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS dataset_lineage (
                child_id INTEGER PRIMARY KEY,
                parent_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                operation_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (child_id) REFERENCES uploaded_files(id),
                FOREIGN KEY (parent_id) REFERENCES uploaded_files(id),
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS drift_monitors (
                user_id INTEGER PRIMARY KEY,
                baseline_file_id INTEGER NOT NULL,
                threshold REAL NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (baseline_file_id) REFERENCES uploaded_files(id)
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS drift_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                baseline_file_id INTEGER NOT NULL,
                current_file_id INTEGER NOT NULL,
                threshold REAL NOT NULL,
                status TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (baseline_file_id) REFERENCES uploaded_files(id),
                FOREIGN KEY (current_file_id) REFERENCES uploaded_files(id)
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS idx_drift_events_owner ON drift_events(user_id, id DESC)")

        connection.commit()
