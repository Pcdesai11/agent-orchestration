from __future__ import annotations

from langgraph.types import Command

from app.db.models import Task, utcnow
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
        result = get_graph().invoke(Command(resume=decision), _config(task_id))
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
