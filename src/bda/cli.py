"""Command line: bda ask "<question>"."""

import os
from typing import Annotated

import typer
from dotenv import find_dotenv, load_dotenv

from bda.sql_guard import MAX_ROWS

app = typer.Typer(add_completion=False, help="Ask business questions about the database.")


@app.callback()
def main() -> None:
    """AI Business Data Agent."""


@app.command()
def ask(question: Annotated[str, typer.Argument(help="A business question.")]) -> None:
    """Answer a business question in natural language."""
    # Load the agent's .env only (OPENAI_API_KEY, BDA_MODEL, DATABASE_URL).
    # Values already set in the environment win.
    load_dotenv(find_dotenv(usecwd=True))
    if not os.environ.get("DATABASE_URL"):
        typer.echo("Error: DATABASE_URL is not set (see .env.example).", err=True)
        raise typer.Exit(1)

    from bda.graph import build_graph  # imported late: LangChain is slow to import

    try:
        result = build_graph().invoke({"question": question, "attempts": 0})
    except Exception as exc:
        # Report only the error type: provider messages can echo parts of keys or URLs.
        typer.echo(
            f"Error: the request failed ({type(exc).__name__}). "
            "Check BDA_MODEL, the API key, DATABASE_URL and the network.",
            err=True,
        )
        raise typer.Exit(1) from None

    rows = len(result.get("rows", []))
    if rows >= MAX_ROWS:
        rows_text = f"{rows} (row limit reached; total matching records unknown)"
    else:
        rows_text = str(rows)

    typer.echo(result["answer"])
    typer.echo(f"\nSQL:\n{result.get('sql') or '(none)'}\n")
    typer.echo(
        f"Rows: {rows_text} | Attempts: {result['attempts']} | "
        f"Tokens: {result.get('input_tokens', 0)} in / {result.get('output_tokens', 0)} out"
    )
    # Exit code 0 only for an answer; failed and declined requests exit with 1.
    if result.get("error") or result.get("declined"):
        raise typer.Exit(1)
