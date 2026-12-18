from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import select

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.config import get_settings
from app.db.models import Escalation, utcnow
from app.db.session import session_scope
from app.llm.client import get_llm
from app.memory.store import get_memory_store
from app.orchestration.events import record_event
from app.orchestration.policies import objective_requests_review, scan_policy
from app.orchestration.prompts import SPECIALIST_SYSTEM, SUPERVISOR_SYSTEM, SYNTHESIZER_SYSTEM
from app.orchestration.state import DeskState
from app.tools.runtime import ToolRuntime

_CHECKPOINTER = None
_GRAPH = None


def _state_blob(state: DeskState, tool_results: dict[str, Any] | None = None) -> str:
    payload = {
        "objective": state.get("objective", ""),
        "specialist_outputs": state.get("specialist_outputs") or {},
        "human_decision": state.get("human_decision") or {},
        "escalated": bool(state.get("escalated")),
        "force_review": bool(state.get("force_review")),
        "instruction": state.get("instruction", ""),
        "tool_results": tool_results or {},
    }
    return "STATE_JSON:\n" + json.dumps(payload, default=str)


def _merge_output(state: DeskState, name: str, output: dict[str, Any]) -> dict[str, Any]:
    outputs = dict(state.get("specialist_outputs") or {})
    outputs[name] = output
    return outputs


def supervisor_node(state: DeskState) -> dict[str, Any]:
    settings = get_settings()
    steps = int(state.get("step_count") or 0)
    if steps >= settings.max_specialist_steps:
        record_event(state["task_id"], "supervisor", "limit", "Stopped after the step limit", "")
        return {"next_agent": "finish", "supervisor_reason": "Step limit reached.", "confidence": 0.4}

    decision = get_llm().complete_json("supervisor", SUPERVISOR_SYSTEM, _state_blob(state))
    nxt = str(decision.get("next") or "finish")
    if nxt not in {"researcher", "analyst", "writer", "reviewer", "escalate", "finish"}:
        nxt = "finish"
    confidence = float(decision.get("confidence") or 0)
    if (
        nxt == "finish"
        and confidence < settings.confidence_threshold
        and not (state.get("human_decision") or {}).get("action")
        and not state.get("escalated")
    ):
        nxt = "escalate"
        decision["reason"] = "Confidence is below the threshold, so a person should review the result."

    # Policy is enforced in code even if a live model tries to skip it.
    policy = scan_policy(state.get("objective", ""))
    approved = (state.get("human_decision") or {}).get("action") == "approve"
    if nxt == "finish" and policy["requires_human"] and not approved and not state.get("escalated"):
        nxt = "escalate"
        decision["reason"] = "Policy requires a person before this request can finish."

    record_event(
        state["task_id"],
        "supervisor",
        "delegate",
        f"Supervisor chose {nxt}",
        str(decision.get("reason") or ""),
        {"next": nxt, "confidence": confidence},
    )
    return {
        "next_agent": nxt,
        "supervisor_reason": str(decision.get("reason") or ""),
        "instruction": str(decision.get("instruction") or ""),
        "confidence": confidence,
        "step_count": steps + 1,
    }


def _run_specialist(state: DeskState, name: str) -> dict[str, Any]:
    tools = ToolRuntime(state["task_id"])
    objective = state.get("objective", "")
    tool_results: dict[str, Any] = {}
    if name == "researcher":
        tool_results["search_memory"] = tools.call("search_memory", query=objective, limit=5)
        tool_results["search_knowledge"] = tools.call("search_knowledge", query=objective, limit=3)
    elif name == "analyst":
        tool_results["search_knowledge"] = tools.call("search_knowledge", query="pilot success metrics", limit=2)
        tool_results["calculate"] = tools.call("calculate", expression="14 - 8")
    elif name == "reviewer":
        draft = ((state.get("specialist_outputs") or {}).get("writer") or {}).get("details", "")
        tool_results["policy_scan"] = tools.call("policy_scan", text=objective)
        tool_results["draft_policy_scan"] = tools.call("policy_scan", text=draft)

    record_event(
        state["task_id"],
        name,
        "tools",
        f"{name.title()} used {len(tools.calls)} tool(s)",
        ", ".join(call["tool"] for call in tools.calls),
        {"calls": tools.calls},
    )
    output = get_llm().complete_json(name, SPECIALIST_SYSTEM[name], _state_blob(state, tool_results))
    for item in output.get("memory_writes") or []:
        if isinstance(item, dict) and item.get("content"):
            tools.call("remember_fact", content=str(item["content"]), kind=str(item.get("kind") or "fact"))

    record_event(
        state["task_id"],
        name,
        "result",
        str(output.get("summary") or f"{name} finished"),
        str(output.get("details") or output.get("notes") or "")[:2000],
        {"confidence": output.get("confidence"), "verdict": output.get("verdict")},
    )
    trace = list(state.get("tool_trace") or [])
    trace.extend(tools.calls)
    update: dict[str, Any] = {
        "specialist_outputs": _merge_output(state, name, output),
        "tool_trace": trace,
        "confidence": float(output.get("confidence") or state.get("confidence") or 0),
    }
    if output.get("needs_escalation") and (state.get("human_decision") or {}).get("action") != "approve":
        update["escalation_reason"] = str(output.get("escalation_reason") or output.get("notes") or "")
    return update


def researcher_node(state: DeskState) -> dict[str, Any]:
    return _run_specialist(state, "researcher")


def analyst_node(state: DeskState) -> dict[str, Any]:
    return _run_specialist(state, "analyst")


def writer_node(state: DeskState) -> dict[str, Any]:
    update = _run_specialist(state, "writer")
    outputs = dict(update["specialist_outputs"])
    # A new draft needs a fresh review.
    outputs.pop("reviewer", None)
    update["specialist_outputs"] = outputs
    return update


def reviewer_node(state: DeskState) -> dict[str, Any]:
    update = _run_specialist(state, "reviewer")
    verdict = (update["specialist_outputs"].get("reviewer") or {}).get("verdict")
    if verdict == "revise":
        outputs = dict(update["specialist_outputs"])
        # Keep the reviewer verdict, and drop the old draft so the writer runs again.
        outputs.pop("writer", None)
        update["specialist_outputs"] = outputs
    return update


def escalate_node(state: DeskState) -> dict[str, Any]:
    reason = state.get("escalation_reason") or state.get("supervisor_reason") or "Human review required"
    draft = ((state.get("specialist_outputs") or {}).get("writer") or {}).get("details", "")
    summary = reason
    # The node restarts on resume, so reuse the open row instead of opening a second one.
    with session_scope() as session:
        existing = session.scalars(
            select(Escalation)
            .where(Escalation.task_id == state["task_id"], Escalation.status == "open")
            .order_by(Escalation.created_at.desc())
        ).first()
        if existing is not None:
            escalation_id = existing.id
        else:
            escalation_id = str(uuid.uuid4())
            session.add(
                Escalation(
                    id=escalation_id,
                    task_id=state["task_id"],
                    reason="policy" if scan_policy(state.get("objective", ""))["requires_human"] else "review",
                    summary=summary,
                    proposed_action=draft or state.get("objective", ""),
                    status="open",
                    created_at=utcnow(),
                )
            )
    record_event(
        state["task_id"],
        "supervisor",
        "escalation",
        "Paused for a human decision",
        summary,
        {"escalation_id": escalation_id},
    )
    decision = interrupt(
        {
            "escalation_id": escalation_id,
            "reason": summary,
            "objective": state.get("objective", ""),
            "proposed_action": draft or state.get("objective", ""),
        }
    )
    if not isinstance(decision, dict):
        decision = {"action": "reject", "note": str(decision)}
    action = str(decision.get("action") or "reject")
    note = str(decision.get("note") or "")
    with session_scope() as session:
        row = session.get(Escalation, escalation_id)
        if row is not None:
            row.status = "resolved"
            row.decision = action
            row.decision_note = note
            row.resolved_at = utcnow()
    record_event(
        state["task_id"],
        "human",
        "decision",
        f"Human chose {action}",
        note,
        {"escalation_id": escalation_id, "action": action},
    )
    update: dict[str, Any] = {
        "escalated": True,
        "escalation_id": escalation_id,
        "human_decision": {"action": action, "note": note},
        "status": "running",
    }
    if action == "revise":
        outputs = dict(state.get("specialist_outputs") or {})
        outputs.pop("writer", None)
        outputs.pop("reviewer", None)
        update["specialist_outputs"] = outputs
        update["instruction"] = note or "Revise the draft with the reviewer's note."
    return update


def synthesize_node(state: DeskState) -> dict[str, Any]:
    result = get_llm().complete_json("synthesizer", SYNTHESIZER_SYSTEM, _state_blob(state))
    answer = str(result.get("answer") or "").strip()
    memory = str(result.get("memory") or "").strip()
    if memory:
        get_memory_store().remember(memory, kind="episode", source_task_id=state["task_id"])
    objective = state.get("objective", "")
    get_memory_store().remember(
        f"Previous request: {objective[:180]}. Outcome summary: {answer[:220]}",
        kind="task",
        source_task_id=state["task_id"],
    )
    record_event(state["task_id"], "synthesizer", "final", "Final answer ready", answer[:2000])
    return {
        "final_answer": answer,
        "confidence": float(result.get("confidence") or state.get("confidence") or 0),
        "status": "completed",
        "next_agent": "finish",
    }


def route_supervisor(state: DeskState) -> str:
    nxt = state.get("next_agent") or "finish"
    if nxt == "finish":
        return "synthesize"
    return nxt


def build_graph(checkpointer):
    builder = StateGraph(DeskState)
    builder.add_node("supervisor", supervisor_node)
    builder.add_node("researcher", researcher_node)
    builder.add_node("analyst", analyst_node)
    builder.add_node("writer", writer_node)
    builder.add_node("reviewer", reviewer_node)
    builder.add_node("escalate", escalate_node)
    builder.add_node("synthesize", synthesize_node)
    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_supervisor,
        {
            "researcher": "researcher",
            "analyst": "analyst",
            "writer": "writer",
            "reviewer": "reviewer",
            "escalate": "escalate",
            "synthesize": "synthesize",
        },
    )
    for name in ("researcher", "analyst", "writer", "reviewer", "escalate"):
        builder.add_edge(name, "supervisor")
    builder.add_edge("synthesize", END)
    return builder.compile(checkpointer=checkpointer)


def _postgres_saver():
    from langgraph.checkpoint.postgres import PostgresSaver

    settings = get_settings()
    conn = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
    saver_cm = PostgresSaver.from_conn_string(conn)
    saver = saver_cm.__enter__()
    saver.setup()
    # Keep the context manager alive for the process lifetime.
    saver._keepalive = saver_cm  # type: ignore[attr-defined]
    return saver


def get_checkpointer():
    global _CHECKPOINTER
    if _CHECKPOINTER is None:
        if get_settings().uses_postgres:
            _CHECKPOINTER = _postgres_saver()
        else:
            _CHECKPOINTER = InMemorySaver()
    return _CHECKPOINTER


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph(get_checkpointer())
    return _GRAPH


def reset_graph() -> None:
    global _GRAPH, _CHECKPOINTER
    _GRAPH = None
    _CHECKPOINTER = None


def initial_state(task_id: str, objective: str) -> DeskState:
    return {
        "task_id": task_id,
        "objective": objective,
        "specialist_outputs": {},
        "tool_trace": [],
        "step_count": 0,
        "escalated": False,
        "force_review": objective_requests_review(objective),
        "status": "running",
    }
