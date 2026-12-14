from contextlib import closing

from werkzeug.security import generate_password_hash

from database import get_db_connection


def create_user(name, email, password):

    password_hash = generate_password_hash(
        password
    )

    with closing(get_db_connection()) as connection:

        cursor = connection.execute(
            """
            INSERT INTO users
            (name, email, password_hash)
            VALUES (?, ?, ?)
            """,
            (
                name,
                email,
                password_hash
            )
        )

        connection.commit()

        return cursor.lastrowid


def get_user_by_email(email):

    with closing(get_db_connection()) as connection:

        return connection.execute(
            """
            SELECT id, name, email, password_hash
            FROM users
            WHERE email = ?
            """,
            (email,)
        ).fetchone()


def get_user_by_id(user_id):

    with closing(get_db_connection()) as connection:

        return connection.execute(
            """
            SELECT id, name, email
            FROM users
            WHERE id = ?
            """,
            (user_id,)
        ).fetchone()