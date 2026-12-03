"""Proves that the agent's database role (bda_reader) can read but never write.

Uses only DATABASE_URL, the same connection the agent will use.
Run with: pytest -m integration
"""

import os
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values
from psycopg import errors, sql

pytestmark = pytest.mark.integration

TABLES = ["sales_reps", "customers", "products", "orders", "order_items"]

# Valid statements that would succeed for a role with write privileges.
WRITE_STATEMENTS = [
    pytest.param(
        "INSERT INTO sales_reps (first_name, last_name, email, region, hire_date) "
        "VALUES ('Test', 'Writer', 'test.writer@example.com', 'Madrid', '2024-01-01')",
        id="insert",
    ),
    pytest.param("UPDATE products SET unit_price = unit_price + 1", id="update"),
    pytest.param("DELETE FROM order_items", id="delete"),
    pytest.param("TRUNCATE order_items", id="truncate"),
    pytest.param("CREATE TABLE bda_probe (id integer)", id="create_table"),
    pytest.param("DROP TABLE order_items", id="drop_table"),
    pytest.param("ALTER TABLE products ADD COLUMN probe integer", id="alter_table"),
]


def _database_url() -> str | None:
    """DATABASE_URL from the environment, or else from .env. Never the admin URL."""
    env_file = Path(__file__).resolve().parent.parent / ".env"
    return os.environ.get("DATABASE_URL") or dotenv_values(env_file).get("DATABASE_URL")


@pytest.fixture
def conn():
    url = _database_url()
    if not url:
        pytest.skip("DATABASE_URL is not set; add it to .env")
    try:
        # Autocommit: each statement runs in its own transaction, as the agent's will.
        connection = psycopg.connect(url, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(
            "Database not reachable via DATABASE_URL "
            f"(is `docker compose up -d` running?): {exc}"
        )
    with connection:
        yield connection


def test_connects_as_reader_role(conn):
    assert conn.execute("SELECT current_user").fetchone()[0] == "bda_reader"


@pytest.mark.parametrize("table", TABLES)
def test_select_returns_rows(conn, table):
    query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
    assert conn.execute(query).fetchone()[0] > 0


@pytest.mark.parametrize("statement", WRITE_STATEMENTS)
def test_write_statements_fail(conn, statement):
    # Either the read-only transaction or the missing privilege must stop it.
    with pytest.raises((errors.ReadOnlySqlTransaction, errors.InsufficientPrivilege)):
        conn.execute(statement)


@pytest.mark.parametrize("statement", WRITE_STATEMENTS)
def test_write_statements_fail_without_read_only_mode(conn, statement):
    # Turn off the read-only layer for this session.
    # Missing privileges alone must still block the write.
    conn.execute("SET default_transaction_read_only = off")
    assert conn.execute("SHOW transaction_read_only").fetchone()[0] == "off"

    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute(statement)


def test_long_query_is_cancelled_by_statement_timeout(conn):
    with pytest.raises(errors.QueryCanceled):
        conn.execute("SELECT pg_sleep(6)")
