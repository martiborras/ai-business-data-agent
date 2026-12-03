"""Validates LLM-generated SQL before it reaches the database.

Every decision is made on the sqlglot syntax tree (AST), never on the raw text.
This is defense in depth: the read-only database role is the real security boundary.
"""

import logging
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, SqlglotError
from sqlglot.optimizer.scope import traverse_scope

ALLOWED_TABLES = frozenset({"sales_reps", "customers", "products", "orders", "order_items"})
MAX_ROWS = 100

DENIED_FUNCTIONS = frozenset(
    {"pg_read_file", "pg_read_binary_file", "pg_ls_dir", "set_config", "current_setting"}
)
# Prefixes cover whole families: pg_sleep_for, dblink_exec, lo_import, ...
DENIED_FUNCTION_PREFIXES = ("pg_sleep", "dblink", "lo_")

WRITE_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Command,  # anything sqlglot cannot model, e.g. VACUUM or GRANT
)

# sqlglot logs a warning for every statement it falls back to Command; we reject those anyway.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    sql: str | None = None  # the rewritten query, when ok
    error: str | None = None  # a message meant for the LLM, when not ok


def _reject(error: str) -> GuardResult:
    return GuardResult(ok=False, error=error)


def _function_name(func: exp.Func) -> str:
    # Unknown functions keep their name; known ones are typed nodes with a canonical name.
    name = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
    return name.lower()


def _check_tables(tree: exp.Expression) -> str | None:
    """Every table must be allowed, or a CTE that is visible where it is used."""
    checked = set()
    try:
        scopes = traverse_scope(tree)
    except SqlglotError:
        return "The query structure is not supported; simplify it."
    for scope in scopes:
        for table in scope.tables:
            checked.add(id(table))
            if table.args.get("db") or table.args.get("catalog"):
                return f"Schema-qualified names are not allowed: {table.sql('postgres')}."
            if not table.name:
                return "Table functions are not allowed in FROM; query the tables directly."
            if table.name in scope.cte_sources:
                continue
            if table.name.lower() not in ALLOWED_TABLES:
                allowed = ", ".join(sorted(ALLOWED_TABLES))
                return f"Table {table.name} is not allowed. Use only: {allowed}."
    # Any table that scope analysis did not reach is rejected rather than trusted.
    if any(id(table) not in checked for table in tree.find_all(exp.Table)):
        return "The query structure is not supported; simplify it."
    return None


def _cap_limit(tree: exp.Query) -> str | None:
    """Ensure the outermost LIMIT is an integer literal of at most MAX_ROWS."""
    limit = tree.args.get("limit")
    if isinstance(limit, exp.Fetch):
        # FETCH ... WITH TIES can return more rows than its count, so only LIMIT is allowed.
        return "FETCH is not allowed; use LIMIT instead."
    if isinstance(limit, exp.Limit):
        value = limit.expression
        if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= MAX_ROWS:
            return None
    # Missing, too large, ALL, NULL or an expression: replace it with the cap.
    tree.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROWS)))
    return None


def validate_sql(sql: str) -> GuardResult:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except ParseError as exc:
        description = exc.errors[0].get("description") if exc.errors else str(exc)
        return _reject(f"SQL could not be parsed: {description}.")

    if len(statements) != 1:
        return _reject(f"Exactly one statement is allowed; got {len(statements)}.")
    tree = statements[0]

    if not isinstance(tree, exp.Select | exp.SetOperation):
        return _reject(f"Only a single SELECT query is allowed; got {type(tree).__name__}.")

    for node in tree.walk():
        if isinstance(node, WRITE_NODES):
            found = type(node).__name__
            return _reject(f"Write and DDL operations are not allowed (found {found}).")
        if isinstance(node, exp.Into):
            return _reject("SELECT ... INTO is not allowed.")
        if isinstance(node, exp.Lock):
            return _reject("SELECT ... FOR UPDATE / FOR SHARE is not allowed.")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in DENIED_FUNCTIONS or name.startswith(DENIED_FUNCTION_PREFIXES):
                return _reject(f"Function {name} is not allowed.")

    error = _check_tables(tree) or _cap_limit(tree)
    if error:
        return _reject(error)
    return GuardResult(ok=True, sql=tree.sql(dialect="postgres"))
