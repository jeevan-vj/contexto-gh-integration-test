"""Task CRUD. A task is a unit of work under a project that groups chat sessions for
cross-session conversation memory (ADR-0007)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.logging import get_logger
from app.models.db import Task
from app.models.schemas import TaskCreate, TaskOut, TaskUpdate
from app.security.query_scope import _validate_project_belongs_to_tenant
from app.security.tenant import enforce_tenant_access
from app.timeutil import utc_now_naive

router = APIRouter(prefix="/api/tasks", tags=["tasks"])
logger = get_logger(__name__)


def _get_owned_task(db: Session, task_id: int, tenant_ids: list[int]) -> Task:
    task = db.scalar(select(Task).where(Task.id == task_id))
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    enforce_tenant_access(task.tenant_id, tenant_ids)
    return task


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskOut:
    enforce_tenant_access(payload.tenant_id, current_user["tenant_ids"])
    _validate_project_belongs_to_tenant(db, payload.tenant_id, payload.project_id)
    task = Task(
        tenant_id=payload.tenant_id,
        project_id=payload.project_id,
        title=payload.title,
        status="open",
        created_by_user_id=current_user["id"],
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    logger.info("task_created", task_id=task.id, tenant_id=task.tenant_id, project_id=task.project_id)
    return TaskOut.model_validate(task)


@router.get("", response_model=list[TaskOut])
def list_tasks(
    tenant_id: int,
    project_id: int | None = None,
    status_filter: str | None = None,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskOut]:
    enforce_tenant_access(tenant_id, current_user["tenant_ids"])
    query = select(Task).where(Task.tenant_id == tenant_id)
    if project_id is not None:
        query = query.where(Task.project_id == project_id)
    if status_filter is not None:
        query = query.where(Task.status == status_filter)
    query = query.order_by(Task.updated_at.desc())
    return [TaskOut.model_validate(t) for t in db.scalars(query).all()]


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskOut:
    task = _get_owned_task(db, task_id, current_user["tenant_ids"])
    return TaskOut.model_validate(task)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskOut:
    task = _get_owned_task(db, task_id, current_user["tenant_ids"])
    if payload.title is None and payload.status is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided to update")
    if payload.title is not None:
        task.title = payload.title
    if payload.status is not None:
        task.status = payload.status
    task.updated_at = utc_now_naive()
    db.commit()
    db.refresh(task)
    logger.info("task_updated", task_id=task.id)
    return TaskOut.model_validate(task)
