"""Result-set comparison for the evaluation. Pure functions, no I/O."""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from itertools import permutations
from typing import Any

TOLERANCE = 0.01


@dataclass(frozen=True)
class Comparison:
    matched: bool
    reason: str
    # Indices of the actual columns that reproduced the expected columns, in expected order.
    # When the actual result has extra columns, these show *which* columns matched, so a
    # coincidental match (e.g. an id column equal to a count) can be spotted in the report.
    columns: tuple[int, ...] = ()


def normalize(value: Any) -> Any:
    """Map database and JSON values onto comparable plain values."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int | float | Decimal):
        return float(value)
    if isinstance(value, dt.datetime):
        # date_trunc returns a timestamp; at midnight it is the same calendar day.
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def _equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= TOLERANCE + 1e-9
    return a == b


def _sort_key(row: tuple) -> tuple:
    return tuple((0, v, "") if isinstance(v, float) else (1, 0.0, str(v)) for v in row)


def compare_results(expected: list[tuple], actual: list[tuple], order_matters: bool) -> Comparison:
    """Compare two result sets, ignoring column names.

    The actual result may have extra columns: it matches when some choice of its columns,
    one per expected column, reproduces every expected column. Missing or wrong requested
    columns therefore still fail.
    """
    expected = [tuple(normalize(v) for v in row) for row in expected]
    actual = [tuple(normalize(v) for v in row) for row in actual]

    if len(expected) != len(actual):
        return Comparison(False, f"row count differs: expected {len(expected)}, got {len(actual)}")
    if not expected:
        return Comparison(True, "both results are empty")

    width = len(expected[0])
    if len(actual[0]) < width:
        return Comparison(False, f"too few columns: expected {width}, got {len(actual[0])}")

    if not order_matters:
        expected.sort(key=_sort_key)
    for columns in permutations(range(len(actual[0])), width):
        projected = [tuple(row[i] for i in columns) for row in actual]
        if not order_matters:
            projected.sort(key=_sort_key)
        pairs = zip(expected, projected, strict=True)
        if all(_equal(a, b) for e, p in pairs for a, b in zip(e, p, strict=True)):
            return Comparison(True, "result set matches", columns)
    return Comparison(False, "values differ: no choice of columns reproduces the expected result")
