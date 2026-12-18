from __future__ import annotations

from sqlalchemy import func, select

from app.db.models import RunEvent, utcnow
from app.db.session import session_scope


def record_event(
    task_id: str,
    agent: str,
    kind: str,
    title: str,
    detail: str = "",
    payload: dict | None = None,
) -> None:
    with session_scope() as session:
        current = session.scalar(select(func.max(RunEvent.seq)).where(RunEvent.task_id == task_id))
        session.add(
            RunEvent(
                task_id=task_id,
                seq=(current or 0) + 1,
                agent=agent,
                kind=kind,
                title=title,
                detail=detail,
                payload=payload or {},
                created_at=utcnow(),
            )
        )
