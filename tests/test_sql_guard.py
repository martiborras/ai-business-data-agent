"""Tests for the SQL guard. Pure unit tests: no database, no LLM."""

import pytest
import sqlglot
from sqlglot import exp

from bda.sql_guard import MAX_ROWS, validate_sql


def limit_of(sql: str) -> int:
    """The outermost LIMIT of a rewritten query."""
    limit = sqlglot.parse_one(sql, dialect="postgres").args["limit"]
    assert isinstance(limit, exp.Limit)
    return int(limit.expression.this)


# --- Accepted queries ---------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT * FROM orders", id="select"),
        pytest.param("SELECT count(*) FROM orders;", id="trailing_semicolon"),
        pytest.param(
            "WITH t AS (SELECT customer_id FROM orders) "
            "SELECT c.name FROM t JOIN customers AS c USING (customer_id)",
            id="cte",
        ),
        pytest.param(
            "SELECT region FROM customers UNION SELECT region FROM sales_reps",
            id="union",
        ),
        pytest.param(
            "SELECT * FROM products WHERE product_id IN (SELECT product_id FROM order_items)",
            id="subquery",
        ),
        pytest.param(
            "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r "
            "WHERE n < 3) SELECT * FROM r",
            id="recursive_cte",
        ),
    ],
)
def test_accepts_read_queries(sql):
    result = validate_sql(sql)
    assert result.ok, result.error
    assert result.error is None


# --- One statement only ---------------------------------------------------------


def test_rejects_second_statement_after_semicolon():
    result = validate_sql("SELECT * FROM orders; DELETE FROM orders")
    assert not result.ok
    assert "one statement" in result.error


@pytest.mark.parametrize("sql", ["", "   ", ";"])
def test_rejects_empty_input(sql):
    assert not validate_sql(sql).ok


# --- Root must be a read query --------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("INSERT INTO orders (customer_id) VALUES (1)", id="insert"),
        pytest.param("UPDATE products SET unit_price = 0", id="update"),
        pytest.param("DELETE FROM orders", id="delete"),
        pytest.param(
            "MERGE INTO products p USING products s ON p.product_id = s.product_id "
            "WHEN MATCHED THEN DELETE",
            id="merge",
        ),
        pytest.param("CREATE TABLE x (id int)", id="create"),
        pytest.param("DROP TABLE orders", id="drop"),
        pytest.param("ALTER TABLE orders ADD COLUMN x int", id="alter"),
        pytest.param("TRUNCATE orders", id="truncate"),
        pytest.param("VACUUM orders", id="command"),
        pytest.param("COPY orders TO '/tmp/orders.csv'", id="copy"),
    ],
)
def test_rejects_non_select_statements(sql):
    result = validate_sql(sql)
    assert not result.ok
    assert "SELECT" in result.error


def test_rejects_write_hidden_in_cte():
    sql = "WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone"
    result = validate_sql(sql)
    assert not result.ok
    assert "Delete" in result.error


def test_rejects_select_into():
    result = validate_sql("SELECT * INTO orders_copy FROM orders")
    assert not result.ok
    assert "INTO" in result.error


@pytest.mark.parametrize("lock", ["FOR UPDATE", "FOR SHARE"])
def test_rejects_row_locks(lock):
    result = validate_sql(f"SELECT * FROM orders {lock}")
    assert not result.ok
    assert "FOR UPDATE" in result.error


def test_rejects_unparseable_sql():
    result = validate_sql("SELECT FROM WHERE")
    assert not result.ok
    assert "could not be parsed" in result.error


# --- Function denylist ------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10)",
        "SELECT pg_catalog.pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_read_binary_file('/etc/passwd')",
        "SELECT * FROM pg_ls_dir('.')",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT current_setting('data_directory')",
        "SELECT dblink_exec('host=x', 'DROP TABLE orders')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT name FROM customers WHERE pg_sleep(1) IS NULL",
    ],
)
def test_rejects_denied_functions(sql):
    result = validate_sql(sql)
    assert not result.ok
    assert "not allowed" in result.error


# --- Table allowlist --------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT * FROM pg_user", id="system_view"),
        pytest.param("SELECT * FROM information_schema.tables", id="info_schema"),
        pytest.param("SELECT * FROM public.orders", id="schema_qualified"),
        pytest.param(
            "SELECT * FROM orders WHERE customer_id IN (SELECT usesysid FROM pg_user)",
            id="in_subquery",
        ),
        pytest.param("SELECT (SELECT count(*) FROM pg_roles)", id="scalar_subquery"),
        pytest.param("SELECT * FROM generate_series(1, 3)", id="table_function"),
    ],
)
def test_rejects_tables_outside_allowlist(sql):
    assert not validate_sql(sql).ok


def test_cte_name_only_counts_where_it_is_visible():
    # pg_user is a CTE inside the subquery, but the outer pg_user is the system view.
    sql = "SELECT * FROM (WITH pg_user AS (SELECT 1) SELECT * FROM pg_user) s, pg_user"
    assert not validate_sql(sql).ok


def test_cte_cannot_read_a_later_cte_name():
    # In the first CTE, pg_user is not yet defined, so it is the system view.
    sql = "WITH a AS (SELECT * FROM pg_user), pg_user AS (SELECT 1) SELECT * FROM a"
    assert not validate_sql(sql).ok


# --- Row limit --------------------------------------------------------------------


def test_adds_limit_when_missing():
    result = validate_sql("SELECT * FROM orders")
    assert limit_of(result.sql) == MAX_ROWS


def test_keeps_small_limit():
    result = validate_sql("SELECT * FROM orders LIMIT 5")
    assert limit_of(result.sql) == 5


def test_caps_large_limit():
    result = validate_sql("SELECT * FROM orders LIMIT 5000")
    assert limit_of(result.sql) == MAX_ROWS


def test_caps_limit_on_union():
    result = validate_sql("SELECT order_id FROM orders UNION SELECT 1 LIMIT 5000")
    assert limit_of(result.sql) == MAX_ROWS


def test_keeps_offset():
    result = validate_sql("SELECT * FROM orders LIMIT 10 OFFSET 20")
    assert limit_of(result.sql) == 10
    assert "OFFSET 20" in result.sql


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("SELECT * FROM orders LIMIT ALL", id="limit_all"),
        pytest.param("SELECT * FROM orders LIMIT NULL", id="limit_null"),
        pytest.param("SELECT * FROM orders LIMIT (SELECT 5000)", id="limit_subquery"),
        pytest.param("SELECT * FROM orders LIMIT 50 + 5000", id="limit_expression"),
    ],
)
def test_limit_that_is_not_a_small_integer_is_replaced(sql):
    result = validate_sql(sql)
    assert result.ok, result.error
    assert limit_of(result.sql) == MAX_ROWS


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "SELECT * FROM orders ORDER BY order_date FETCH FIRST 5 ROWS WITH TIES",
            id="with_ties",
        ),
        pytest.param("SELECT * FROM orders FETCH FIRST 5000 ROWS ONLY", id="fetch"),
    ],
)
def test_rejects_fetch(sql):
    result = validate_sql(sql)
    assert not result.ok
    assert "LIMIT" in result.error
