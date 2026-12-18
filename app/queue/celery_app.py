from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "agent_orchestration",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.queue.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_always_eager=settings.celery_eager,
    task_eager_propagates=True,
    broker_connection_retry_on_startup=True,
)
