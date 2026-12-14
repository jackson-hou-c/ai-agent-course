"""Celery 应用配置：承载文档同步、解析、Embedding 和索引长任务。"""

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "ab_expert",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.ab_expert.tasks.ingestion_tasks",
        "app.ab_expert.tasks.inbound_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    task_default_queue="ingestion",
    task_routes={
        "ab_expert.process_knowledge_document": {"queue": "ingestion"},
        "ab_expert.process_inbound_run": {"queue": "agent"},
    },
    task_soft_time_limit=60 * 20,
    task_time_limit=60 * 25,
    worker_prefetch_multiplier=1,
)
