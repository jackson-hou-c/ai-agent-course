"""校验 C3 Celery 应用和任务注册配置。"""

from app.ab_expert.tasks.celery_app import celery_app


def test_celery_task_routes_to_ingestion_queue() -> None:
    route = celery_app.conf.task_routes["ab_expert.process_knowledge_document"]

    assert route["queue"] == "ingestion"
    assert celery_app.conf.task_soft_time_limit < celery_app.conf.task_time_limit


def test_ingestion_task_is_registered() -> None:
    celery_app.loader.import_default_modules()

    assert "ab_expert.process_knowledge_document" in celery_app.tasks
    assert (
        celery_app.conf.task_routes["ab_expert.process_inbound_run"]["queue"]
        == "agent"
    )
