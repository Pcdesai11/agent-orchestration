from app.db.session import init_db
from app.orchestration.runner import execute_task, resume_task
from app.queue.celery_app import celery_app


@celery_app.task(name="orchestration.execute_task")
def execute_task_job(task_id: str) -> str:
    init_db()
    execute_task(task_id)
    return task_id


@celery_app.task(name="orchestration.resume_task")
def resume_task_job(task_id: str, decision: dict) -> str:
    init_db()
    resume_task(task_id, decision)
    return task_id
