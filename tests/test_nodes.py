"""Unit tests for how query results are described to the answer model (no DB, no LLM)."""

from bda.nodes import ANSWER_ROWS, describe_result
from bda.sql_guard import MAX_ROWS

COLUMNS = ["order_id"]


def rows(n: int) -> list[tuple]:
    return [(i,) for i in range(n)]


def test_small_result_is_complete():
    info, table = describe_result(COLUMNS, rows(3))
    assert info == "3 rows returned"
    assert len(table.splitlines()) == 1 + 3  # header + rows


def test_empty_result():
    info, _ = describe_result(COLUMNS, [])
    assert info == "0 rows returned"


def test_long_result_is_truncated_and_says_so():
    info, table = describe_result(COLUMNS, rows(50))
    assert info.startswith("50 rows returned")
    assert f"only the first {ANSWER_ROWS} are shown" in info
    assert "row limit" not in info  # 50 < MAX_ROWS: this is the full result
    assert len(table.splitlines()) == 1 + ANSWER_ROWS


def test_capped_result_says_total_is_unknown():
    info, _ = describe_result(COLUMNS, rows(MAX_ROWS))
    assert info.startswith(f"{MAX_ROWS} rows returned")
    assert "row limit" in info
    assert "total number of matching records is unknown" in info
    assert f"only the first {ANSWER_ROWS} are shown" in info
