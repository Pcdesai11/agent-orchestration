"""Carry the Vercel demo desk in the browser between serverless requests."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, select

from app.db.models import Escalation, MemoryRecord, RunEvent, Task, utcnow
from app.db.session import init_db, reset_engine, session_scope
from app.memory.store import get_memory_store, reset_memory_store
from app.orchestration.graph import reset_graph


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _parse(value: str | None) -> datetime:
    if not value:
        return utcnow()
    return datetime.fromisoformat(value)


def export_state() -> dict[str, Any]:
    with session_scope() as session:
        tasks = session.scalars(select(Task).order_by(Task.created_at.asc())).all()
        events = session.scalars(select(RunEvent).order_by(RunEvent.id.asc())).all()
        escalations = session.scalars(select(Escalation).order_by(Escalation.created_at.asc())).all()
        memory = session.scalars(select(MemoryRecord).order_by(MemoryRecord.created_at.asc())).all()
        return {
            "tasks": [
                {
                    "id": row.id,
                    "objective": row.objective,
                    "status": row.status,
                    "result": row.result,
                    "error": row.error,
                    "confidence": row.confidence,
                    "created_at": _iso(row.created_at),
                    "updated_at": _iso(row.updated_at),
                }
                for row in tasks
            ],
            "events": [
                {
                    "task_id": row.task_id,
                    "seq": row.seq,
                    "agent": row.agent,
                    "kind": row.kind,
                    "title": row.title,
                    "detail": row.detail,
                    "payload": row.payload or {},
                    "created_at": _iso(row.created_at),
                }
                for row in events
            ],
            "escalations": [
                {
                    "id": row.id,
                    "task_id": row.task_id,
                    "reason": row.reason,
                    "summary": row.summary,
                    "proposed_action": row.proposed_action,
                    "status": row.status,
                    "decision": row.decision,
                    "decision_note": row.decision_note,
                    "created_at": _iso(row.created_at),
                    "resolved_at": _iso(row.resolved_at),
                }
                for row in escalations
            ],
            "memory": [
                {
                    "id": row.id,
                    "kind": row.kind,
                    "content": row.content,
                    "source_task_id": row.source_task_id,
                    "extra": row.extra or {},
                    "created_at": _iso(row.created_at),
                }
                for row in memory
            ],
            "vectors": get_memory_store().export_vectors(),
        }


def import_state(state: dict[str, Any] | None) -> None:
    reset_graph()
    reset_memory_store()
    reset_engine()
    init_db()
    payload = state or {}
    with session_scope() as session:
        session.execute(delete(RunEvent))
        session.execute(delete(Escalation))
        session.execute(delete(MemoryRecord))
        session.execute(delete(Task))
        for row in payload.get("tasks") or []:
            session.add(
                Task(
                    id=row["id"],
                    objective=row["objective"],
                    status=row["status"],
                    result=row.get("result"),
                    error=row.get("error"),
                    confidence=row.get("confidence"),
                    created_at=_parse(row.get("created_at")),
                    updated_at=_parse(row.get("updated_at")),
                )
            )
        for row in payload.get("events") or []:
            session.add(
                RunEvent(
                    task_id=row["task_id"],
                    seq=row["seq"],
                    agent=row["agent"],
                    kind=row["kind"],
                    title=row["title"],
                    detail=row.get("detail") or "",
                    payload=row.get("payload") or {},
                    created_at=_parse(row.get("created_at")),
                )
            )
        for row in payload.get("escalations") or []:
            session.add(
                Escalation(
                    id=row["id"],
                    task_id=row["task_id"],
                    reason=row["reason"],
                    summary=row["summary"],
                    proposed_action=row.get("proposed_action") or "",
                    status=row["status"],
                    decision=row.get("decision"),
                    decision_note=row.get("decision_note"),
                    created_at=_parse(row.get("created_at")),
                    resolved_at=_parse(row["resolved_at"]) if row.get("resolved_at") else None,
                )
            )
        for row in payload.get("memory") or []:
            session.add(
                MemoryRecord(
                    id=row["id"],
                    kind=row["kind"],
                    content=row["content"],
                    source_task_id=row.get("source_task_id"),
                    extra=row.get("extra") or {},
                    created_at=_parse(row.get("created_at")),
                )
            )
    reset_memory_store()
    get_memory_store().import_vectors(payload.get("vectors") or {})
