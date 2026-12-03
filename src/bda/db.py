"""Database access for the agent. Uses only DATABASE_URL, the read-only role."""

import os
from typing import Any

import psycopg
from psycopg import sql

from bda.sql_guard import ALLOWED_TABLES, MAX_ROWS

SAMPLE_ROWS = 3


def connect() -> psycopg.Connection:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set.")
    conn = psycopg.connect(url, connect_timeout=5)
    conn.read_only = True  # every transaction on this connection is READ ONLY
    return conn


def describe_schema() -> str:
    """Columns, types, keys, CHECK constraints and sample rows of the allowed tables."""
    tables = sorted(ALLOWED_TABLES)
    with connect() as conn:
        columns = conn.execute(
            """
            SELECT table_name, column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = ANY(%s)
            ORDER BY table_name, ordinal_position
            """,
            (tables,),
        ).fetchall()
        constraints = conn.execute(
            """
            SELECT conrelid::regclass::text, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE contype IN ('p', 'f', 'c') AND conrelid::regclass::text = ANY(%s)
            ORDER BY 1, contype DESC, 2
            """,
            (tables,),
        ).fetchall()

        parts = []
        for table in tables:
            lines = [f"TABLE {table}"]
            lines += [
                f"  {name} {data_type}{' NOT NULL' if nullable == 'NO' else ''}"
                for t, name, data_type, nullable in columns
                if t == table
            ]
            lines += [f"  {definition}" for t, definition in constraints if t == table]
            cur = conn.execute(
                sql.SQL("SELECT * FROM {} LIMIT %s").format(sql.Identifier(table)),
                (SAMPLE_ROWS,),
            )
            lines.append("  Sample rows (" + ", ".join(d.name for d in cur.description) + "):")
            lines += ["    " + " | ".join(map(str, row)) for row in cur.fetchall()]
            parts.append("\n".join(lines))
    return "\n\n".join(parts)


def run_query(query: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Run one query in a read-only transaction and return at most MAX_ROWS rows."""
    with connect() as conn:
        cur = conn.execute(query)
        columns = [d.name for d in cur.description or []]
        rows = cur.fetchmany(MAX_ROWS)
        conn.rollback()  # nothing to keep: end the read-only transaction explicitly
    return columns, rows
