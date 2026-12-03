"""The LangGraph workflow: load schema -> generate -> validate -> execute -> answer."""

from functools import partial

from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from bda import nodes
from bda.llm import build_llm
from bda.state import AgentState

MAX_ATTEMPTS = 3  # the first try plus 2 retries


def _retry_or_fail(state: AgentState) -> str:
    return "generate_sql" if state["attempts"] < MAX_ATTEMPTS else "fail"


def route_after_validate(state: AgentState) -> str:
    return "execute_sql" if state.get("error") is None else _retry_or_fail(state)


def route_after_execute(state: AgentState) -> str:
    return "answer" if state.get("error") is None else _retry_or_fail(state)


def build_graph(llm: BaseChatModel | None = None):
    llm = llm or build_llm()
    graph = StateGraph(AgentState)

    graph.add_node("load_schema", nodes.load_schema)
    graph.add_node("generate_sql", partial(nodes.generate_sql, llm=llm))
    graph.add_node("validate_sql", nodes.validate_sql)
    graph.add_node("execute_sql", nodes.execute_sql)
    graph.add_node("answer", partial(nodes.answer, llm=llm))
    graph.add_node("fail", nodes.fail)

    graph.add_edge(START, "load_schema")
    graph.add_edge("load_schema", "generate_sql")
    graph.add_edge("generate_sql", "validate_sql")
    graph.add_conditional_edges(
        "validate_sql", route_after_validate, ["execute_sql", "generate_sql", "fail"]
    )
    graph.add_conditional_edges(
        "execute_sql", route_after_execute, ["answer", "generate_sql", "fail"]
    )
    graph.add_edge("answer", END)
    graph.add_edge("fail", END)

    return graph.compile()
