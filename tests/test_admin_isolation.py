from pathlib import Path

AGENT_SOURCE = Path(__file__).resolve().parent.parent / "src" / "bda"


def test_agent_code_never_references_admin_credentials():
    # CLAUDE.md: ADMIN_DATABASE_URL and .env.admin must never reach the agent process.
    source = "".join(path.read_text() for path in AGENT_SOURCE.rglob("*.py"))
    assert "ADMIN_DATABASE_URL" not in source
    assert ".env.admin" not in source
