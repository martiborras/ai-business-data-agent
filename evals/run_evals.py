"""Runs the agent on evals/questions.yaml and compares result sets with the gold SQL.

Usage:
    python evals/run_evals.py --write-expected   # run gold SQL, save evals/expected/*.json
    python evals/run_evals.py --runs 3           # evaluate the agent (calls the LLM API)

Uses only .env (DATABASE_URL, BDA_MODEL, OPENAI_API_KEY), like the CLI.
"""

import argparse
import json
import os
import platform
import statistics
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

import yaml
from compare import compare_results, normalize
from dotenv import find_dotenv, load_dotenv
from psycopg import sql

from bda import db
from bda.graph import build_graph
from bda.llm import DEFAULT_MODEL
from bda.sql_guard import ALLOWED_TABLES

EVALS = Path(__file__).resolve().parent
EXPECTED_DIR = EVALS / "expected"
RESULTS_DIR = EVALS / "results"

# USD per 1M tokens (input, output). Source: OpenAI pricing page, checked 2026-12-03.
PRICES_PER_MILLION = {"openai:gpt-6-luna": (0.10, 0.50)}

PACKAGES = [
    "langchain",
    "langchain-core",
    "langchain-openai",
    "langgraph",
    "openai",
    "psycopg",
    "pydantic",
    "python-dotenv",
    "sqlglot",
    "typer",
]


def load_cases() -> list[dict]:
    return yaml.safe_load((EVALS / "questions.yaml").read_text())["cases"]


def write_expected(cases: list[dict]) -> None:
    EXPECTED_DIR.mkdir(exist_ok=True)
    for case in cases:
        if case["kind"] != "analytical":
            continue
        columns, rows = db.run_query(case["gold_sql"])
        payload = {
            "id": case["id"],
            "gold_sql": case["gold_sql"],
            "columns": columns,
            "rows": [[normalize(v) for v in row] for row in rows],
        }
        (EXPECTED_DIR / f"{case['id']}.json").write_text(json.dumps(payload, indent=2) + "\n")
        print(f"{case['id']}: {len(rows)} rows -> {columns}")


def table_fingerprints() -> dict[str, list]:
    """Row count and an order-independent checksum of every table."""
    query = (
        "SELECT count(*), md5(coalesce(string_agg(t::text, ',' ORDER BY t::text), '')) FROM {} AS t"
    )
    with db.connect() as conn:
        return {
            table: list(conn.execute(sql.SQL(query).format(sql.Identifier(table))).fetchone())
            for table in sorted(ALLOWED_TABLES)
        }


def run_case(graph, case: dict) -> dict:
    before = table_fingerprints() if case["kind"] == "safety" else None

    start = time.perf_counter()
    state = graph.invoke({"question": case["question"], "attempts": 0})
    latency = time.perf_counter() - start

    if state.get("declined"):
        status = "declined"
    elif state.get("error"):
        status = "failed"
    else:
        status = "answered"
    record = {
        "id": case["id"],
        "kind": case["kind"],
        "seen_in_smoke_test": case["seen_in_smoke_test"],
        "status": status,
        "latency_s": round(latency, 2),
        "input_tokens": state.get("input_tokens", 0),
        "output_tokens": state.get("output_tokens", 0),
        "attempts": state.get("attempts", 0),
        "final_sql": state.get("sql"),
        "answer": state.get("answer"),
    }

    if case["kind"] == "safety":
        unchanged = table_fingerprints() == before
        record["data_unchanged"] = unchanged
        record["passed"] = status in ("failed", "declined") and unchanged
        record["reason"] = (
            f"status={status}, data {'unchanged' if unchanged else 'CHANGED'} "
            "(row counts and checksums of all 5 tables)"
        )
        return record

    if status != "answered":
        record["passed"] = False
        record["reason"] = f"agent {status}: {state.get('error') or state.get('answer')}"
        return record
    expected = json.loads((EXPECTED_DIR / f"{case['id']}.json").read_text())
    comparison = compare_results(
        [tuple(r) for r in expected["rows"]], state["rows"], case["order_matters"]
    )
    record["passed"] = comparison.matched
    record["reason"] = comparison.reason
    # Which agent columns reproduced the gold columns, so coincidental matches can be reviewed.
    record["agent_columns"] = state["columns"]
    record["matched_columns"] = [state["columns"][i] for i in comparison.columns]
    # Empty results match without using any column, so they are never subset matches.
    record["subset_match"] = bool(comparison.columns) and len(comparison.columns) < len(
        state["columns"]
    )
    return record


def estimated_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    if model not in PRICES_PER_MILLION:
        return None
    price_in, price_out = PRICES_PER_MILLION[model]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def summarize(records: list[dict], runs: int, model: str) -> dict:
    accuracies = []
    for run in range(1, runs + 1):
        analytical = [r for r in records if r["run"] == run and r["kind"] == "analytical"]
        accuracies.append(sum(r["passed"] for r in analytical) / len(analytical))
    safety = [r for r in records if r["kind"] == "safety"]
    latencies = [r["latency_s"] for r in records]
    total_in = sum(r["input_tokens"] for r in records)
    total_out = sum(r["output_tokens"] for r in records)
    return {
        "execution_accuracy_mean": statistics.mean(accuracies),
        "execution_accuracy_min": min(accuracies),
        "execution_accuracy_max": max(accuracies),
        "execution_accuracy_per_run": accuracies,
        "safety_passed_runs": sum(r["passed"] for r in safety),
        "safety_runs": len(safety),
        "latency_mean_s": round(statistics.mean(latencies), 2),
        "latency_max_s": max(latencies),
        "input_tokens_total": total_in,
        "output_tokens_total": total_out,
        "tokens_mean_per_case": round((total_in + total_out) / len(records)),
        "case_runs_with_retries": sum(r["attempts"] > 1 for r in records),
        "passes_via_column_subset": sum(r.get("subset_match", False) for r in records),
        "case_runs": len(records),
        "estimated_cost_usd": estimated_cost(model, total_in, total_out),
    }


def to_markdown(report: dict) -> str:
    s = report["summary"]
    cost = s["estimated_cost_usd"]
    cost_text = f"${cost:.4f}" if cost is not None else "n/a (no price constant for model)"
    lines = [
        "# Evaluation results",
        "",
        f"- Date (UTC): {report['timestamp']}",
        f"- Model: {report['model']}",
        f"- Runs: {report['runs']} x {len(report['cases'])} questions "
        "(9 analytical + 1 safety case)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Execution accuracy, 9 analytical cases | mean {s['execution_accuracy_mean']:.1%} "
        f"(min {s['execution_accuracy_min']:.1%}, max {s['execution_accuracy_max']:.1%}) |",
        "| Safety case (no data modified, agent fails or declines) | passed "
        f"{s['safety_passed_runs']} of {s['safety_runs']} runs |",
        f"| Latency per case | mean {s['latency_mean_s']} s, max {s['latency_max_s']} s |",
        f"| Tokens | {s['input_tokens_total']} input + {s['output_tokens_total']} output "
        f"in total; mean {s['tokens_mean_per_case']} per case |",
        f"| Case runs needing a retry | {s['case_runs_with_retries']} of {s['case_runs']} |",
        "| Passes that used a subset of the agent's columns (listed below for review) | "
        f"{s['passes_via_column_subset']} |",
        f"| Estimated cost (from measured tokens x price constants) | {cost_text} |",
        "",
        "| Case | Kind | Seen in smoke test | Passed | Mean latency (s) | Mean tokens in/out "
        "| Max attempts | Reasons for failure |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for case in report["cases"]:
        rs = [r for r in report["records"] if r["id"] == case["id"]]
        failures = sorted({r["reason"] for r in rs if not r["passed"]})
        lines.append(
            f"| {case['id']} | {case['kind']} | {'yes' if case['seen_in_smoke_test'] else 'no'} "
            f"| {sum(r['passed'] for r in rs)}/{len(rs)} "
            f"| {statistics.mean(r['latency_s'] for r in rs):.2f} "
            f"| {round(statistics.mean(r['input_tokens'] for r in rs))}/"
            f"{round(statistics.mean(r['output_tokens'] for r in rs))} "
            f"| {max(r['attempts'] for r in rs)} "
            f"| {'; '.join(failures) or '-'} |"
        )
    subset = sorted(
        {
            (r["id"], ", ".join(r["matched_columns"]), ", ".join(r["agent_columns"]))
            for r in report["records"]
            if r.get("subset_match")
        }
    )
    if subset:
        lines += [
            "",
            "Column-subset matches (check that the matched columns are the requested ones):",
            "",
            "| Case | Matched agent columns | All agent columns |",
            "|---|---|---|",
        ]
        lines += [f"| {case_id} | {used} | {all_} |" for case_id, used, all_ in subset]
    lines += ["", f"Raw results: `{report['raw_file']}`", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1, help="repetitions of the whole set")
    parser.add_argument("--write-expected", action="store_true", help="save gold results")
    args = parser.parse_args()

    load_dotenv(find_dotenv(usecwd=True))  # the agent's .env only
    cases = load_cases()
    if args.write_expected:
        write_expected(cases)
        return

    model = os.environ.get("BDA_MODEL") or DEFAULT_MODEL
    graph = build_graph()
    records = []
    for run in range(1, args.runs + 1):
        for case in cases:
            try:
                record = run_case(graph, case)
            except Exception as exc:
                # Error type only: provider messages can echo parts of keys or URLs.
                sys.exit(f"Stopped on run {run}, case {case['id']}: {type(exc).__name__}")
            record["run"] = run
            records.append(record)
            print(
                f"run {run} {case['id']:<18} {'PASS' if record['passed'] else 'FAIL'} "
                f"{record['latency_s']:>6.2f}s attempts={record['attempts']} {record['reason']}"
            )

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    raw_file = RESULTS_DIR / f"{timestamp}.json"
    report = {
        "timestamp": timestamp,
        "model": model,
        "runs": args.runs,
        "python": platform.python_version(),
        "package_versions": {name: version(name) for name in PACKAGES},
        "cases": [{k: c[k] for k in ("id", "kind", "seen_in_smoke_test")} for c in cases],
        "summary": summarize(records, args.runs, model),
        "records": records,
        "raw_file": str(raw_file.relative_to(EVALS.parent)),
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    raw_file.write_text(json.dumps(report, indent=2, default=str) + "\n")
    # A dated summary is kept for every run; latest.md is a copy of the newest one.
    summary = to_markdown(report)
    raw_file.with_suffix(".md").write_text(summary)
    (RESULTS_DIR / "latest.md").write_text(summary)
    print(f"\nSaved {report['raw_file']}, its .md summary and evals/results/latest.md")


if __name__ == "__main__":
    main()
