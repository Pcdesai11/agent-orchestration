from __future__ import annotations

import os
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic import BaseModel

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.schemas import EscalationDecision, MemoryCreate, MemorySearch, TaskCreate
from app.config import get_settings
from app.db.models import Escalation, RunEvent, Task, utcnow
from app.db.session import init_db, session_scope
from app.demo_state import export_state, import_state
from app.memory.store import get_memory_store
from app.orchestration.runner import execute_task, resume_task
from app.queue.tasks import execute_task_job, resume_task_job

@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Agent Orchestration", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _dispatch_execute(task_id: str) -> None:
    if get_settings().celery_eager:
        execute_task(task_id)
        return
    execute_task_job.delay(task_id)


def _dispatch_resume(task_id: str, decision: dict) -> None:
    if get_settings().celery_eager:
        resume_task(task_id, decision)
        return
    resume_task_job.delay(task_id, decision)


def _task_payload(task: Task) -> dict:
    return {
        "id": task.id,
        "objective": task.objective,
        "status": task.status,
        "result": task.result,
        "error": task.error,
        "confidence": task.confidence,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }


@app.get("/health")
def health() -> dict:
    settings = get_settings()
    checks = {"database": False, "memory": False, "redis": False}
    try:
        with session_scope() as session:
            session.execute(select(1))
        checks["database"] = True
    except Exception as exc:  # noqa: BLE001
        checks["database_error"] = str(exc)
    try:
        checks["memory"] = get_memory_store().ping()
    except Exception as exc:  # noqa: BLE001
        checks["memory_error"] = str(exc)
    if settings.celery_eager:
        checks["redis"] = True
        checks["queue"] = "in-process"
    else:
        try:
            import redis

            client = redis.Redis.from_url(settings.redis_url)
            checks["redis"] = bool(client.ping())
        except Exception as exc:  # noqa: BLE001
            checks["redis_error"] = str(exc)
    status = "ok" if checks["database"] and checks["memory"] else "degraded"
    return {
        "status": status,
        "llm_mode": settings.resolved_llm_mode(),
        "persistence": "browser" if os.getenv("VERCEL") else "server",
        "checks": checks,
    }


@app.post("/tasks")
def create_task(body: TaskCreate) -> dict:
    task_id = str(uuid.uuid4())
    with session_scope() as session:
        session.add(Task(id=task_id, objective=body.objective.strip(), status="queued", created_at=utcnow(), updated_at=utcnow()))
    _dispatch_execute(task_id)
    with session_scope() as session:
        task = session.get(Task, task_id)
        return _task_payload(task)


@app.get("/tasks")
def list_tasks() -> list[dict]:
    with session_scope() as session:
        rows = session.scalars(select(Task).order_by(Task.created_at.desc()).limit(100)).all()
        return [_task_payload(row) for row in rows]


@app.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(404, "Task not found")
        events = session.scalars(
            select(RunEvent).where(RunEvent.task_id == task_id).order_by(RunEvent.seq.asc())
        ).all()
        escalations = session.scalars(select(Escalation).where(Escalation.task_id == task_id)).all()
        payload = _task_payload(task)
        payload["events"] = [
            {
                "seq": event.seq,
                "agent": event.agent,
                "kind": event.kind,
                "title": event.title,
                "detail": event.detail,
                "payload": event.payload,
                "created_at": event.created_at.isoformat(),
            }
            for event in events
        ]
        payload["escalations"] = [_escalation_payload(item) for item in escalations]
        return payload


@app.get("/memory")
def list_memory() -> list[dict]:
    return get_memory_store().list_recent()


@app.post("/memory")
def create_memory(body: MemoryCreate) -> dict:
    return get_memory_store().remember(body.content, kind=body.kind)


@app.post("/memory/search")
def search_memory(body: MemorySearch) -> list[dict]:
    return get_memory_store().search(body.query, limit=body.limit)


@app.get("/escalations")
def list_escalations(status: str | None = "open") -> list[dict]:
    with session_scope() as session:
        stmt = select(Escalation).order_by(Escalation.created_at.desc())
        if status:
            stmt = stmt.where(Escalation.status == status)
        rows = session.scalars(stmt.limit(100)).all()
        return [_escalation_payload(row) for row in rows]


@app.post("/escalations/{escalation_id}/resolve")
def resolve_escalation(escalation_id: str, body: EscalationDecision) -> dict:
    if body.action not in {"approve", "reject", "revise"}:
        raise HTTPException(400, "action must be approve, reject, or revise")
    with session_scope() as session:
        row = session.get(Escalation, escalation_id)
        if row is None:
            raise HTTPException(404, "Escalation not found")
        if row.status != "open":
            raise HTTPException(409, "Escalation is already resolved")
        task_id = row.task_id
    _dispatch_resume(task_id, {"action": body.action, "note": body.note})
    with session_scope() as session:
        task = session.get(Task, task_id)
        row = session.get(Escalation, escalation_id)
        return {"task": _task_payload(task), "escalation": _escalation_payload(row)}


_DESK_LOCK = threading.Lock()


class DeskCall(BaseModel):
    path: str
    method: str = "GET"
    body: dict | None = None
    state: dict | None = None


@app.post("/desk")
def desk(call: DeskCall) -> dict:
    """Run one desk request against state the browser sends back.

    Vercel instances do not share SQLite or checkpoints, so the page keeps the
    latest snapshot and returns it on the next call.
    """
    with _DESK_LOCK:
        import_state(call.state)
        result = _dispatch_desk(call)
        return {"result": result, "state": export_state()}


def _dispatch_desk(call: DeskCall):
    path = call.path.split("?", 1)[0]
    method = call.method.upper()
    body = call.body or {}
    if method == "GET" and path == "/health":
        return health()
    if method == "GET" and path == "/tasks":
        return list_tasks()
    if method == "GET" and path.startswith("/tasks/"):
        return get_task(path.removeprefix("/tasks/"))
    if method == "POST" and path == "/tasks":
        return create_task(TaskCreate(**body))
    if method == "GET" and path == "/memory":
        return list_memory()
    if method == "POST" and path == "/memory":
        return create_memory(MemoryCreate(**body))
    if method == "POST" and path == "/memory/search":
        return search_memory(MemorySearch(**body))
    if method == "GET" and path == "/escalations":
        status = "open"
        if "status=" in call.path:
            status = call.path.split("status=", 1)[1]
        return list_escalations(status or None)
    if method == "POST" and path.startswith("/escalations/") and path.endswith("/resolve"):
        escalation_id = path.removeprefix("/escalations/").removesuffix("/resolve")
        return resolve_escalation(escalation_id, EscalationDecision(**body))
    raise HTTPException(404, "Unknown desk request")


WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"


@app.get("/{full_path:path}")
def spa(full_path: str):
    if not WEB_DIST.exists():
        raise HTTPException(404, "Desk UI has not been built")
    candidate = (WEB_DIST / full_path).resolve()
    if full_path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = WEB_DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    raise HTTPException(404, "Desk UI has not been built")


def _escalation_payload(row: Escalation) -> dict:
    return {
        "id": row.id,
        "task_id": row.task_id,
        "reason": row.reason,
        "summary": row.summary,
        "proposed_action": row.proposed_action,
        "status": row.status,
        "decision": row.decision,
        "decision_note": row.decision_note,
        "created_at": row.created_at.isoformat(),
        "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
    }
