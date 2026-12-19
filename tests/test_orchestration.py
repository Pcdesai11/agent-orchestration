import uuid

from app.db.models import Escalation, Task, utcnow
from app.db.session import session_scope
from app.memory.store import get_memory_store
from app.orchestration.graph import reset_graph
from app.orchestration.runner import execute_task, resume_task
from sqlalchemy import select


def _create(objective: str) -> str:
    task_id = str(uuid.uuid4())
    with session_scope() as session:
        session.add(Task(id=task_id, objective=objective, status="queued", created_at=utcnow(), updated_at=utcnow()))
    return task_id


def test_happy_path_delegates_and_writes_memory():
    task_id = _create("Draft a launch brief for the Northline campus pilot.")
    execute_task(task_id)
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.status == "completed"
        assert task.result
        assert "launch brief" in task.result.lower() or "Northline" in task.result
    memories = get_memory_store().list_recent()
    assert memories
    hits = get_memory_store().search("Northline campus pilot", limit=3)
    assert hits


def test_second_run_recalls_memory():
    first = _create("Draft a launch brief for the Northline campus pilot.")
    execute_task(first)
    second = _create("Update the launch brief using what we already decided about the Northline campus pilot.")
    execute_task(second)
    with session_scope() as session:
        task = session.get(Task, second)
        assert task.status == "completed"
        assert "Prior memory was used" in (task.result or "")


def test_risky_request_escalates_and_resumes_on_approval():
    task_id = _create("Email the launch brief to every student and publish it on the public site.")
    execute_task(task_id)
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.status == "awaiting_human"
        escalation = session.scalars(select(Escalation).where(Escalation.task_id == task_id)).one()
        assert escalation.status == "open"
        escalation_id = escalation.id

    resume_task(task_id, {"action": "approve", "note": "Send only after the office reviews the list."})
    with session_scope() as session:
        task = session.get(Task, task_id)
        escalation = session.get(Escalation, escalation_id)
        assert task.status == "completed"
        assert escalation.status == "resolved"
        assert escalation.decision == "approve"
        assert "approved" in (task.result or "").lower()


def test_resume_replays_when_the_checkpoint_is_gone():
    task_id = _create("Email the launch brief to every campus partner.")
    execute_task(task_id)
    reset_graph()
    resume_task(task_id, {"action": "approve", "note": "Approved for the demo."})
    with session_scope() as session:
        task = session.get(Task, task_id)
        escalation = session.scalars(select(Escalation).where(Escalation.task_id == task_id)).one()
        assert task.status == "completed"
        assert escalation.status == "resolved"
        assert escalation.decision == "approve"


def test_rejection_stops_the_run():
    task_id = _create("Delete the pilot records and email every student.")
    execute_task(task_id)
    resume_task(task_id, {"action": "reject", "note": "Keep the records."})
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.status == "completed"
        assert "rejected" in (task.result or "").lower()
