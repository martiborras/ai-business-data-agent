"""Graph tests with a fake chat model (no API calls) and the real read-only database."""

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from bda.graph import MAX_ATTEMPTS, build_graph

pytestmark = pytest.mark.integration

USAGE = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}
VALID_SQL = "SELECT count(*) AS orders FROM orders"
INVALID_SQL = "DELETE FROM orders"


class FakeChatModel(GenericFakeChatModel):
    """Returns scripted SQL for structured calls and scripted answers for plain calls."""

    sql_replies: list[str]

    def with_structured_output(self, schema, *, include_raw=False, **kwargs):
        def reply(_prompt):
            # Same shape as a real model with include_raw=True.
            return {
                "raw": AIMessage(content="", usage_metadata=USAGE),
                "parsed": schema(sql=self.sql_replies.pop(0), rationale="scripted"),
                "parsing_error": None,
            }

        return RunnableLambda(reply)


def fake_model(*sql_replies: str) -> FakeChatModel:
    answers = iter([AIMessage(content="There are 2000 orders.", usage_metadata=USAGE)])
    return FakeChatModel(messages=answers, sql_replies=list(sql_replies))


@pytest.fixture(autouse=True)
def _reader_database(monkeypatch, database_url):
    monkeypatch.setenv("DATABASE_URL", database_url)


def run(llm: FakeChatModel) -> dict:
    return build_graph(llm).invoke({"question": "How many orders are there?", "attempts": 0})


def test_happy_path():
    result = run(fake_model(VALID_SQL))

    assert result["error"] is None
    assert result["attempts"] == 1
    assert result["sql"].endswith("LIMIT 100")  # rewritten by the guard
    assert result["columns"] == ["orders"]
    assert result["rows"] == [(2000,)]
    assert result["answer"] == "There are 2000 orders."
    # Two LLM calls (generate + answer), accumulated by the reducer.
    assert (result["input_tokens"], result["output_tokens"]) == (200, 20)


def test_retries_after_invalid_sql():
    result = run(fake_model(INVALID_SQL, VALID_SQL))

    assert result["error"] is None
    assert result["attempts"] == 2
    assert result["rows"] == [(2000,)]
    assert result["input_tokens"] == 300


def test_gives_up_after_max_attempts():
    llm = fake_model(*[INVALID_SQL] * MAX_ATTEMPTS)
    result = run(llm)

    assert result["attempts"] == MAX_ATTEMPTS
    assert "Only a single SELECT" in result["error"]
    assert result["answer"].startswith("Sorry, I could not answer")
    assert "rows" not in result  # the database was never queried
    assert llm.sql_replies == []  # exactly MAX_ATTEMPTS generations, no more
