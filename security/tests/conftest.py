"""Shared helpers for the security tests: connect as a given database role, as the
administrator, and the S3 / Mongo clients. Integration tests need the stack running
and `security-init` applied (`docker compose up -d` does both)."""
import os

import pytest
import psycopg2

PG_HOST = os.environ.get("PG_HOST", "postgres")


def pg_connect(user: str, password: str, dbname: str, autocommit: bool = True):
    connection = psycopg2.connect(host=PG_HOST, port=5432, user=user, password=password,
                                  dbname=dbname, connect_timeout=5)
    connection.autocommit = autocommit
    return connection


@pytest.fixture(scope="session")
def admin():
    """Administrator connection factory: `admin("dw")` returns a connection to that database."""
    user = os.environ.get("PG_ADMIN_USER", "postgres")
    password = os.environ.get("PG_ADMIN_PASSWORD", "postgres_dev")
    opened = []

    def factory(dbname="postgres"):
        connection = pg_connect(user, password, dbname)
        opened.append(connection)
        return connection

    yield factory
    for connection in opened:
        connection.close()


@pytest.fixture(scope="session")
def role_connect():
    """`role_connect("bi_lector", "dw")` -> connection authenticated as that role (password from the environment)."""
    from security import roles

    passwords = roles.role_passwords(os.environ)
    opened = []

    def factory(role: str, dbname: str):
        connection = pg_connect(role, passwords[role], dbname)
        opened.append(connection)
        return connection

    yield factory
    for connection in opened:
        connection.close()


@pytest.fixture(scope="session")
def s3():
    from security import storage

    return storage.make_client()
