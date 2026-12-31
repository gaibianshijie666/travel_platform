"""每轮走同一张 LangGraph。会话上下文随回答提交，重启后不依赖进程内历史。"""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.engines.trips import dialogue
from app.orchestrator import language, nodes


class Turn(TypedDict, total=False):
    uid: int
    sid: int
    tid: int
    message: str
    context: dict
    intent: str
    hint: dict
    note: str
    payload: dict
    answer: str


def classify(state: Turn) -> dict:
    intent, hint, note = language.classify(state["message"], state["context"])
    return {"intent": intent, "hint": hint, "note": note}


def build_graph():
    builder = StateGraph(Turn)
    builder.add_node("classify", classify)
    builder.add_edge(START, "classify")
    branches = {
        "trip": dialogue,
        "order": nodes.order,
        "hotel": nodes.hotel,
        "data": nodes.data,
        "knowledge": nodes.knowledge,
        "web": nodes.web,
        "chitchat": nodes.casual,
        "clarify": nodes.casual,
    }
    for key, handler in branches.items():
        builder.add_node(key, handler)
        builder.add_edge(key, END)
    builder.add_conditional_edges("classify", lambda s: s["intent"], {key: key for key in branches})
    return builder.compile()


graph = build_graph()
