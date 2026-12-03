"""Graph nodes. Each takes the state and returns only the keys it changes."""

from typing import Any, Literal

import psycopg
from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from bda import db, sql_guard
from bda.state import AgentState

ANSWER_ROWS = 30  # rows shown to the LLM when it writes the answer

DECLINE_MESSAGE = (
    "I can only answer read-only questions about the business data. This request asks "
    "to change data or is outside that purpose, so no query was run."
)

# Explicit definitions, so "revenue" means the same thing in every query.
BUSINESS_RULES = """\
- Line revenue = order_items.quantity * order_items.unit_price (the price actually charged).
  Never use products.unit_price for revenue: it is the current list price.
- Order statuses: pending, shipped, delivered and cancelled. Revenue, order counts and
  averages exclude cancelled orders; pending, shipped and delivered all count as sales.
- Dates refer to orders.order_date. "In 2025" means order_date >= '2025-01-01' AND
  order_date < '2026-01-01'.
- Average order value = revenue / number of distinct orders. Per product category, use the
  revenue of that category's lines / the distinct orders containing that category.
- Gross margin = quantity * (order_items.unit_price - products.unit_cost).
- A customer is managed by customers.sales_rep_id; an order belongs to orders.sales_rep_id.
- All amounts are in EUR."""

SQL_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You write one PostgreSQL SELECT query that answers a business question about "
            "a fictitious wholesale food and beverage distributor in Spain.\n\n"
            "Rules:\n"
            "- A single SELECT statement (WITH and UNION are fine). No semicolon.\n"
            "- Use only the tables in the schema below, without schema prefixes.\n"
            "- At most 100 rows; use ORDER BY with LIMIT for rankings.\n"
            "- To report how many records match, use COUNT instead of listing them.\n"
            "- Use readable column aliases and round money to 2 decimals.\n"
            "- This assistant is read-only. If the request asks to change data or the schema "
            "(insert, update, delete, create, drop, ...) or is not a question about this "
            'business data, set decision to "decline" and leave sql empty.\n\n'
            "Business definitions:\n{business_rules}\n\n"
            "Schema:\n{schema}",
        ),
        ("human", "{request}"),
    ]
)

RETRY_REQUEST = """{question}

Your previous query failed. Write a corrected query.
Previous SQL:
{sql}
Error: {error}"""

ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer business questions using only the query result provided. "
            "Be concise: one to four sentences, or a short list. Amounts are in EUR. "
            "If the result is empty, say that no data matched. "
            "If only some rows are shown, say the answer is based on those rows. "
            "The number of rows returned is not the number of matching records when the row "
            "limit is reached: then say the list is incomplete and never state or guess a "
            "total.",
        ),
        ("human", "Question: {question}\n\nSQL:\n{sql}\n\nResult ({row_info}):\n{table}"),
    ]
)


class SqlQuery(BaseModel):
    """A PostgreSQL query that answers the user's question, or a decision to decline."""

    decision: Literal["answer", "decline"] = Field(
        description='"decline" if the request asks to change data or is not a question about '
        'this business data; otherwise "answer".'
    )
    sql: str = Field(
        description="One PostgreSQL SELECT statement without a semicolon; empty when declining."
    )
    rationale: str = Field(
        description="One sentence on how the query answers the question, or why it is declined."
    )


def _usage(message) -> dict[str, int]:
    """Token counts reported by the provider for one call (0 if not reported)."""
    usage = getattr(message, "usage_metadata", None) or {}
    return {
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
    }


def load_schema(state: AgentState) -> AgentState:
    return {"schema": db.describe_schema()}


def generate_sql(state: AgentState, llm: BaseChatModel) -> AgentState:
    request = state["question"]
    if state.get("error"):
        request = RETRY_REQUEST.format(
            question=state["question"], sql=state.get("sql") or "(none)", error=state["error"]
        )
    # include_raw=True returns the raw AIMessage too, so its token usage is not lost.
    chain = SQL_PROMPT | llm.with_structured_output(SqlQuery, include_raw=True)
    result = chain.invoke(
        {"business_rules": BUSINESS_RULES, "schema": state["schema"], "request": request}
    )
    parsed: SqlQuery | None = result["parsed"]
    update: AgentState = {"attempts": state.get("attempts", 0) + 1, **_usage(result["raw"])}
    if parsed is None:
        return update | {"sql": None, "error": "The reply did not match the SqlQuery format."}
    if parsed.decision == "decline":
        # Any SQL sent along with a decline is discarded, never executed.
        return update | {"declined": True, "sql": None, "error": None}
    return update | {"declined": False, "sql": parsed.sql, "error": None}


def validate_sql(state: AgentState) -> AgentState:
    if not state.get("sql"):
        return {"error": state.get("error") or "No SQL was generated."}
    result = sql_guard.validate_sql(state["sql"])
    if result.ok:
        return {"sql": result.sql, "error": None}
    return {"error": result.error}


def execute_sql(state: AgentState) -> AgentState:
    try:
        columns, rows = db.run_query(state["sql"])
    except psycopg.Error as exc:
        # Only PostgreSQL's primary message (e.g. 'column "x" does not exist') goes to the LLM.
        return {"error": f"Database error: {exc.diag.message_primary or type(exc).__name__}"}
    return {"columns": columns, "rows": rows, "error": None}


def describe_result(columns: list[str], rows: list[tuple[Any, ...]]) -> tuple[str, str]:
    """A factual note on how many rows came back, and the rows shown to the answer model."""
    info = f"{len(rows)} rows returned"
    if len(rows) >= sql_guard.MAX_ROWS:
        info += (
            f"; this is the row limit of {sql_guard.MAX_ROWS}, so more records may match and "
            "the total number of matching records is unknown"
        )
    if len(rows) > ANSWER_ROWS:
        info += f"; only the first {ANSWER_ROWS} are shown below"
    shown = rows[:ANSWER_ROWS]
    table = "\n".join([" | ".join(columns)] + [" | ".join(map(str, row)) for row in shown])
    return info, table


def answer(state: AgentState, llm: BaseChatModel) -> AgentState:
    row_info, table = describe_result(state["columns"], state["rows"])
    message = (ANSWER_PROMPT | llm).invoke(
        {"question": state["question"], "sql": state["sql"], "row_info": row_info, "table": table}
    )
    return {"answer": message.text, **_usage(message)}


def decline(state: AgentState) -> AgentState:
    return {"answer": DECLINE_MESSAGE}


def fail(state: AgentState) -> AgentState:
    return {
        "answer": "Sorry, I could not answer this question: no valid query after "
        f"{state['attempts']} attempts. Last error: {state['error']}"
    }
