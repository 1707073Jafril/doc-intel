from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.logging import setup_logging

settings = get_settings()

celery_app = Celery("docintel", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,  # a crashed worker's task is redelivered instead of lost
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # OCR tasks are long; don't let one worker hoard them
    task_track_started=True,
    result_expires=3600,
    task_always_eager=settings.celery_eager,
    task_eager_propagates=False,
    task_routes={
        "documents.ocr_pages": {"queue": "ocr"},
        "documents.*": {"queue": "default"},
    },
    task_default_queue="default",
    imports=("app.tasks.process_document",),
)


@worker_process_init.connect
def _init_worker(**_: object) -> None:
    setup_logging()
