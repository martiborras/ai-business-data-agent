import os
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values

# CI sets BDA_REQUIRE_DB=1: the mandatory database tests must fail there, never skip.
REQUIRE_DB = os.environ.get("BDA_REQUIRE_DB") == "1"


def _database_unavailable(reason: str):
    if REQUIRE_DB:
        pytest.fail(f"{reason} (BDA_REQUIRE_DB=1, so this is an error)")
    pytest.skip(reason)


@pytest.fixture
def database_url() -> str:
    """DATABASE_URL from the environment, or else from .env. Never the admin URL.

    Skips the test when the URL is missing or the database is not reachable,
    unless BDA_REQUIRE_DB=1.
    """
    env_file = Path(__file__).resolve().parent.parent / ".env"
    url = os.environ.get("DATABASE_URL") or dotenv_values(env_file).get("DATABASE_URL")
    if not url:
        _database_unavailable("DATABASE_URL is not set; add it to .env")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        _database_unavailable(
            f"Database not reachable via DATABASE_URL (is `docker compose up -d` running?): {exc}"
        )
    return url
