"""Unit tests for the evaluation's result-set comparison."""

import datetime as dt
from decimal import Decimal

from compare import compare_results

EXPECTED = [("Alice", 10.0), ("Bob", 20.0)]


def test_identical_results_match():
    assert compare_results(EXPECTED, [("Alice", 10.0), ("Bob", 20.0)], order_matters=True).matched


def test_row_order_ignored_unless_it_matters():
    reversed_rows = [("Bob", 20.0), ("Alice", 10.0)]
    assert compare_results(EXPECTED, reversed_rows, order_matters=False).matched
    assert not compare_results(EXPECTED, reversed_rows, order_matters=True).matched


def test_column_order_and_names_are_ignored():
    assert compare_results(EXPECTED, [(10.0, "Alice"), (20.0, "Bob")], order_matters=True).matched


def test_numeric_tolerance():
    within = [("Alice", Decimal("10.004")), ("Bob", 20)]
    outside = [("Alice", 10.02), ("Bob", 20.0)]
    assert compare_results(EXPECTED, within, order_matters=True).matched
    assert not compare_results(EXPECTED, outside, order_matters=True).matched


def test_extra_columns_pass_when_a_subset_matches():
    with_id = [(1, "Alice", 10.0), (2, "Bob", 20.0)]
    result = compare_results(EXPECTED, with_id, order_matters=True)
    assert result.matched
    assert result.columns == (1, 2)  # the report can show which columns were used


def test_extra_columns_do_not_hide_a_wrong_requested_column():
    # The revenue column is wrong; the unrelated extra id column cannot stand in for it.
    wrong_revenue = [(1, "Alice", 11.0), (2, "Bob", 21.0)]
    assert not compare_results(EXPECTED, wrong_revenue, order_matters=True).matched


def test_coincidental_match_is_visible_in_matched_columns():
    # An id column that happens to equal the expected values matches by value alone.
    # The comparison cannot know this; it reports the column used so a reviewer can.
    coincidence = [("Alice", 10, 99.0), ("Bob", 20, 98.0)]
    result = compare_results(EXPECTED, coincidence, order_matters=True)
    assert result.matched
    assert result.columns == (0, 1)


def test_missing_column_fails():
    assert not compare_results(EXPECTED, [("Alice",), ("Bob",)], order_matters=True).matched


def test_row_count_must_match():
    result = compare_results(EXPECTED, [("Alice", 10.0)], order_matters=False)
    assert not result.matched
    assert result.reason.startswith("row count differs")


def test_empty_results():
    assert compare_results([], [], order_matters=False).matched
    assert not compare_results([], [("Alice",)], order_matters=False).matched
    assert not compare_results(EXPECTED, [], order_matters=False).matched


def test_midnight_timestamp_matches_date():
    expected = [("2025-01-01", 5.0)]
    actual = [(dt.datetime(2025, 1, 1, tzinfo=dt.UTC), Decimal("5.00"))]
    assert compare_results(expected, actual, order_matters=True).matched
