import argparse
import uuid

from app.db.models import Task, utcnow
from app.db.session import init_db, session_scope
from app.orchestration.runner import execute_task


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one orchestration task in process.")
    parser.add_argument("objective")
    args = parser.parse_args()
    init_db()
    task_id = str(uuid.uuid4())
    with session_scope() as session:
        session.add(Task(id=task_id, objective=args.objective, status="queued", created_at=utcnow(), updated_at=utcnow()))
    execute_task(task_id)
    with session_scope() as session:
        task = session.get(Task, task_id)
        print(task.status)
        print(task.result or task.error or "")


if __name__ == "__main__":
    main()
