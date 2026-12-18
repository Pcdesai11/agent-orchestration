from __future__ import annotations

from langgraph.types import Command

from sqlalchemy import select

from app.db.models import Escalation, RunEvent, Task, utcnow
from app.db.session import session_scope
from app.orchestration.events import record_event
from app.orchestration.graph import get_graph, initial_state, reset_graph


def _config(task_id: str) -> dict:
    return {"configurable": {"thread_id": task_id}}


def _interrupted(result: object) -> bool:
    interrupts = getattr(result, "interrupts", None)
    if interrupts:
        return True
    if isinstance(result, dict) and result.get("__interrupt__"):
        return True
    return False


def _final_values(task_id: str, result: object) -> dict:
    if isinstance(result, dict) and result.get("final_answer"):
        return result
    snapshot = get_graph().get_state(_config(task_id))
    return dict(snapshot.values or {})


def execute_task(task_id: str) -> None:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise KeyError(task_id)
        task.status = "running"
        task.updated_at = utcnow()
        objective = task.objective

    record_event(task_id, "system", "start", "Run started", objective)
    try:
        result = get_graph().invoke(initial_state(task_id, objective), _config(task_id))
        _store_outcome(task_id, result)
    except Exception as exc:
        with session_scope() as session:
            task = session.get(Task, task_id)
            if task is not None:
                task.status = "failed"
                task.error = str(exc)
                task.updated_at = utcnow()
        record_event(task_id, "system", "error", "Run failed", str(exc))
        raise


def resume_task(task_id: str, decision: dict) -> None:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise KeyError(task_id)
        task.status = "running"
        task.updated_at = utcnow()
    record_event(task_id, "system", "resume", "Run resumed after a human decision", str(decision))
    try:
        snapshot = get_graph().get_state(_config(task_id))
        if snapshot.values:
            result = get_graph().invoke(Command(resume=decision), _config(task_id))
        else:
            result = _replay_after_decision(task_id, decision)
        _store_outcome(task_id, result)
    except Exception as exc:
        with session_scope() as session:
            task = session.get(Task, task_id)
            if task is not None:
                task.status = "failed"
                task.error = str(exc)
                task.updated_at = utcnow()
        record_event(task_id, "system", "error", "Resume failed", str(exc))
        raise


def _replay_after_decision(task_id: str, decision: dict) -> dict:
    """Continue a paused run when this process no longer has the checkpoint.

    Serverless demo instances do not share memory, so the browser sends the
    task rows back and the graph runs again with the recorded human decision.
    """
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise KeyError(task_id)
        objective = task.objective
        row = session.scalars(
            select(Escalation)
            .where(Escalation.task_id == task_id)
            .order_by(Escalation.created_at.desc())
        ).first()
        if row is not None:
            row.status = "resolved"
            row.decision = str(decision.get("action") or "reject")
            row.decision_note = str(decision.get("note") or "")
            row.resolved_at = utcnow()
        for event in session.scalars(select(RunEvent).where(RunEvent.task_id == task_id)).all():
            session.delete(event)

    record_event(task_id, "system", "start", "Run started", objective)
    record_event(
        task_id,
        "human",
        "decision",
        f"Human chose {decision.get('action') or 'reject'}",
        str(decision.get("note") or ""),
        {"action": decision.get("action") or "reject"},
    )
    state = initial_state(task_id, objective)
    state["human_decision"] = {
        "action": str(decision.get("action") or "reject"),
        "note": str(decision.get("note") or ""),
    }
    state["escalated"] = True
    if state["human_decision"]["action"] == "revise":
        state["instruction"] = state["human_decision"]["note"] or "Revise the draft with the reviewer's note."
    return get_graph().invoke(state, _config(task_id))


def _store_outcome(task_id: str, result: object) -> None:
    snapshot = get_graph().get_state(_config(task_id))
    pending = bool(getattr(snapshot, "interrupts", None)) or bool(snapshot.next)
    values = _final_values(task_id, result)
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            return
        if pending or _interrupted(result) or not values.get("final_answer"):
            task.status = "awaiting_human"
            task.updated_at = utcnow()
            return
        task.status = "completed"
        task.result = values.get("final_answer")
        task.confidence = values.get("confidence")
        task.updated_at = utcnow()
    record_event(task_id, "system", "complete", "Run completed", values.get("final_answer") or "")


def rebuild() -> None:
    reset_graph()
