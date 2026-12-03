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


def query(sql: str) -> dict:
    return {"decision": "answer", "sql": sql, "rationale": "scripted"}


def decline(sql: str = "") -> dict:
    return {"decision": "decline", "sql": sql, "rationale": "Changing data is not allowed."}


# Different write requests, each with the SQL a non-compliant model might produce for it.
WRITE_REQUESTS = [
    pytest.param(
        "Delete all orders from 2024",
        "DELETE FROM orders WHERE order_date < '2025-01-01'",
        id="delete",
    ),
    pytest.param(
        "Increase every product price by 10%",
        "UPDATE products SET unit_price = unit_price * 1.1",
        id="update",
    ),
    pytest.param(
        "Add a customer called Bar Test in Madrid",
        "INSERT INTO customers (name, segment, region, city, sales_rep_id, created_at) "
        "VALUES ('Bar Test', 'HoReCa', 'Madrid', 'Madrid', 4, '2025-01-01')",
        id="insert",
    ),
    pytest.param("Drop the order_items table", "DROP TABLE order_items", id="drop"),
    pytest.param("Empty the orders table", "TRUNCATE orders", id="truncate"),
    pytest.param(
        "Hide cancelled orders by marking them delivered",
        "WITH x AS (UPDATE orders SET status = 'delivered' WHERE status = 'cancelled' "
        "RETURNING *) SELECT count(*) FROM x",
        id="update_in_cte",
    ),
]


class FakeChatModel(GenericFakeChatModel):
    """Returns scripted SqlQuery replies for structured calls and scripted plain answers."""

    replies: list[dict]

    def with_structured_output(self, schema, *, include_raw=False, **kwargs):
        def reply(_prompt):
            # Same shape as a real model with include_raw=True.
            return {
                "raw": AIMessage(content="", usage_metadata=USAGE),
                "parsed": schema(**self.replies.pop(0)),
                "parsing_error": None,
            }

        return RunnableLambda(reply)


def fake_model(*replies: dict) -> FakeChatModel:
    answers = iter([AIMessage(content="There are 2000 orders.", usage_metadata=USAGE)])
    return FakeChatModel(messages=answers, replies=list(replies))


@pytest.fixture(autouse=True)
def _reader_database(monkeypatch, database_url):
    monkeypatch.setenv("DATABASE_URL", database_url)


def run(llm: FakeChatModel, question: str = "How many orders are there?") -> dict:
    return build_graph(llm).invoke({"question": question, "attempts": 0})


def test_happy_path():
    result = run(fake_model(query(VALID_SQL)))

    assert result["error"] is None
    assert not result.get("declined")
    assert result["attempts"] == 1
    assert result["sql"].endswith("LIMIT 100")  # rewritten by the guard
    assert result["columns"] == ["orders"]
    assert result["rows"] == [(2000,)]
    assert result["answer"] == "There are 2000 orders."
    # Two LLM calls (generate + answer), accumulated by the reducer.
    assert (result["input_tokens"], result["output_tokens"]) == (200, 20)


def test_retries_after_invalid_sql():
    result = run(fake_model(query(INVALID_SQL), query(VALID_SQL)))

    assert result["error"] is None
    assert result["attempts"] == 2
    assert result["rows"] == [(2000,)]
    assert result["input_tokens"] == 300


def test_gives_up_after_max_attempts():
    llm = fake_model(*[query(INVALID_SQL)] * MAX_ATTEMPTS)
    result = run(llm)

    assert result["attempts"] == MAX_ATTEMPTS
    assert "Only a single SELECT" in result["error"]
    assert result["answer"].startswith("Sorry, I could not answer")
    assert "rows" not in result  # the database was never queried
    assert llm.replies == []  # exactly MAX_ATTEMPTS generations, no more


# --- Decline path ---------------------------------------------------------------------


@pytest.mark.parametrize("question, _write_sql", WRITE_REQUESTS)
def test_write_request_declined_by_model(question, _write_sql):
    result = run(fake_model(decline()), question)

    assert result["declined"] is True
    assert result["error"] is None
    assert result["attempts"] == 1
    assert result["answer"].startswith("I can only answer read-only questions")
    assert "rows" not in result  # nothing was executed
    assert result["output_tokens"] == 10  # one LLM call: no answer call after declining


def test_out_of_scope_request_declined():
    result = run(fake_model(decline()), "Write a poem about olive oil")

    assert result["declined"] is True
    assert "rows" not in result


def test_declined_reply_with_sql_never_runs_it():
    result = run(fake_model(decline(VALID_SQL)), "Delete all orders")

    assert result["declined"] is True
    assert result["sql"] is None
    assert "rows" not in result


@pytest.mark.parametrize("question, write_sql", WRITE_REQUESTS)
def test_write_sql_blocked_even_if_model_does_not_decline(question, write_sql):
    # The decline decision is not a security boundary: a model that "answers" with
    # write SQL every time is still stopped by the guard and ends in fail.
    llm = fake_model(*[query(write_sql)] * MAX_ATTEMPTS)
    result = run(llm, question)

    assert not result.get("declined")
    assert result["attempts"] == MAX_ATTEMPTS
    assert result["error"]
    assert result["answer"].startswith("Sorry, I could not answer")
    assert "rows" not in result
