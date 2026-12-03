"""The state that flows through the graph."""

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    question: str
    schema: str  # schema description shown to the LLM
    sql: str | None  # last generated (or guard-rewritten) query
    error: str | None  # last validation or database error; None means the step succeeded
    attempts: int  # SQL generations so far
    rows: list[tuple[Any, ...]]
    columns: list[str]
    answer: str
    # operator.add is a reducer: node updates are added to the total instead of replacing it.
    input_tokens: Annotated[int, operator.add]
    output_tokens: Annotated[int, operator.add]
