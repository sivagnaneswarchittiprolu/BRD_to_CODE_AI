"""LangGraph wiring — classify → retrieve → generate → judge, judge loop
capped. `checkpointer` is injectable: pass a SqliteSaver for resumable runs
(run.py does), or None for plain in-memory invocation (tests)."""
from langgraph.graph import StateGraph, START, END
from state import GraphState
from config import settings
from agents import a2_classifier, a3_retriever, a4_generator, a5_judge


def _route_after_judge(state: GraphState) -> str:
    verdict = state.get("verdict")
    if verdict and verdict.passed:
        return "ok"
    if state.get("attempts", 0) >= settings().max_retries:
        return "ok"            # give up after the cap — bounded loop
    return "revise"


def build_graph(checkpointer=None):
    g = StateGraph(GraphState)
    g.add_node("classify", a2_classifier.run)
    g.add_node("retrieve", a3_retriever.run)
    g.add_node("generate", a4_generator.run)
    g.add_node("judge",    a5_judge.run)

    g.add_edge(START, "classify")
    g.add_edge("classify", "retrieve")
    g.add_edge("retrieve", "generate")
    g.add_edge("generate", "judge")
    g.add_conditional_edges("judge", _route_after_judge,
                            {"revise": "generate", "ok": END})
    return g.compile(checkpointer=checkpointer)


def thread_id_for(brd_name: str, requirement_id: str) -> str:
    """Stable run identifier: same BRD + requirement → same thread, so a
    re-run resumes its checkpoint instead of starting blind."""
    return f"{brd_name}::{requirement_id}"
