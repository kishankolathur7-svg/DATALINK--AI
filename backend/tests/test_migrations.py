import sqlite3
from concurrent.futures import ThreadPoolExecutor
from app import create_app


def test_legacy_database_migration_preserves_users_and_datasets(tmp_path):
    database = tmp_path / "legacy.db"
    connection = sqlite3.connect(database)
    connection.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                            password_hash TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE uploaded_files (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL, file_type TEXT NOT NULL, file_size INTEGER NOT NULL,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (user_id) REFERENCES users(id));
        INSERT INTO users (id, name, email, password_hash) VALUES (1, 'Existing', 'existing@example.com', 'hash');
        INSERT INTO uploaded_files (id, user_id, original_name, stored_name, file_type, file_size)
            VALUES (2, 1, 'data.csv', 'original.csv', 'csv', 42);
    """)
    connection.commit()
    connection.close()
    settings = {"TESTING": True, "DATABASE_PATH": str(database), "SESSION_COOKIE_SECURE": False}
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert len(list(pool.map(lambda _: create_app(settings), range(4)))) == 4
    create_app(settings)
    connection = sqlite3.connect(database)
    assert connection.execute("SELECT name, email FROM users WHERE id = 1").fetchone() == ("Existing", "existing@example.com")
    assert connection.execute("SELECT original_name, stored_name, archived_at FROM uploaded_files WHERE id = 2").fetchone() == ("data.csv", "original.csv", None)
    assert {row[1] for row in connection.execute("PRAGMA table_info(experiments)")} >= {"model_name", "model_sha256"}
    connection.close()
