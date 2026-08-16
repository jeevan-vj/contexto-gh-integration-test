"""Celery tasks for the incident context-graph projection."""

from celery import shared_task

from app.context_graph.projection import project_context_graph_source_sync
from app.logging import get_logger

logger = get_logger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    max_retries=3,
    acks_late=True,
    expires=3600,
)
def project_context_graph_source(
    self,
    tenant_id: int,
    project_id: int,
    source_name: str,
    source_type: str,
) -> dict:
    try:
        return project_context_graph_source_sync(
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
        )
    except Exception as exc:
        logger.warning(
            "context_graph_projection_failed",
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            error=str(exc),
        )
        raise
