import os
from pathlib import Path

import psycopg
import pytest
from dotenv import dotenv_values


@pytest.fixture
def database_url() -> str:
    """DATABASE_URL from the environment, or else from .env. Never the admin URL.

    Skips the test when the URL is missing or the database is not reachable.
    """
    env_file = Path(__file__).resolve().parent.parent / ".env"
    url = os.environ.get("DATABASE_URL") or dotenv_values(env_file).get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set; add it to .env")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        pytest.skip(
            f"Database not reachable via DATABASE_URL (is `docker compose up -d` running?): {exc}"
        )
    return url
