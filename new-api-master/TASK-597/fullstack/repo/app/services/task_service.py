from datetime import datetime

from flask import current_app
from sqlalchemy.exc import IntegrityError
from sqlalchemy import case, desc, func, or_

from ..extensions import db
from ..models import TaskActionLog, TaskItem, User
from ..permissions import has_permission
from .audit_service import log_action
from .notification_service import push_notification


VALID_STATUSES = {"pending", "in_progress", "resolved", "closed"}
VALID_PRIORITIES = {"low", "medium", "high"}


def _base_query_for_user(user):
    q = TaskItem.query.filter(TaskItem.site_id == user.site_id)
    if not has_permission(user, "tasks.manage"):
        q = q.filter(
            (TaskItem.assignee_id == user.id) | (TaskItem.created_by_id == user.id)
        )
    return q


def _filtered_query_for_user(user, include_closed=False, filters=None):
    q = _base_query_for_user(user)
    filters = filters or {}

    status = filters.get("status")
    priority = filters.get("priority")
    assignee_id = filters.get("assignee_id")
    source_event_type = filters.get("source_event_type")
    keyword = (filters.get("q") or "").strip().lower()
    mine_only = filters.get("mine_only") == "1"

    if mine_only:
        q = q.filter(TaskItem.assignee_id == user.id)

    if status in VALID_STATUSES:
        q = q.filter(TaskItem.status == status)
    elif not include_closed:
        q = q.filter(TaskItem.status != "closed")

    if priority in VALID_PRIORITIES:
        q = q.filter(TaskItem.priority == priority)

    if assignee_id == "unassigned":
        q = q.filter(TaskItem.assignee_id.is_(None))
    elif assignee_id:
        try:
            q = q.filter(TaskItem.assignee_id == int(assignee_id))
        except ValueError:
            q = q.filter(TaskItem.id == -1)

    if source_event_type:
        q = q.filter(TaskItem.source_event_type == source_event_type)

    if keyword:
        q = q.filter(
            or_(
                func.lower(TaskItem.title).contains(keyword),
                func.lower(TaskItem.description).contains(keyword),
                func.lower(TaskItem.source_ref).contains(keyword),
            )
        )

    return q


def list_tasks_for_user(user, include_closed=False, filters=None):
    q = _filtered_query_for_user(user, include_closed=include_closed, filters=filters)

    return q.order_by(TaskItem.id.desc()).all()


def list_tasks_page_for_user(
    user,
    include_closed=False,
    filters=None,
    page=None,
    page_size=None,
    sort_by="id",
    sort_dir="desc",
):
    q = _filtered_query_for_user(user, include_closed=include_closed, filters=filters)

    page = _parse_positive_int(page, "page", default=1)
    page_size = min(100, _parse_positive_int(page_size, "page_size", default=10))
    sort_expr = _task_sort_expression(sort_by, sort_dir)

    total = q.count()
    total_pages = max(1, (total + page_size - 1) // page_size)
    if page > total_pages:
        page = total_pages

    items = q.order_by(sort_expr).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "sort_by": sort_by,
        "sort_dir": sort_dir,
    }


def task_filter_options(user):
    q = _base_query_for_user(user)
    events = [
        row[0]
        for row in q.with_entities(TaskItem.source_event_type)
        .filter(TaskItem.source_event_type.isnot(None))
        .distinct()
        .order_by(TaskItem.source_event_type.asc())
        .all()
    ]
    return {"source_event_types": events}


def task_status_counts(user):
    q = _base_query_for_user(user)
    rows = (
        q.with_entities(TaskItem.status, func.count(TaskItem.id))
        .group_by(TaskItem.status)
        .all()
    )
    counts = {k: 0 for k in VALID_STATUSES}
    for status, count in rows:
        counts[status] = count
    counts["all"] = sum(counts.values())
    return counts


def create_task(actor, payload):
    priority = payload.get("priority", "medium")
    if priority not in VALID_PRIORITIES:
        raise ValueError("Invalid priority")

    assignee_id = payload.get("assignee_id")
    if assignee_id is not None:
        assignee = db.session.get(User, assignee_id)
        if not assignee or assignee.site_id != actor.site_id or not assignee.is_active:
            raise ValueError("Assignee not found")

    task = TaskItem(
        site_id=actor.site_id,
        title=payload["title"],
        description=payload.get("description", ""),
        source_event_type=payload.get("source_event_type"),
        source_ref=payload.get("source_ref"),
        priority=priority,
        status="pending",
        due_at=payload.get("due_at"),
        assignee_id=payload.get("assignee_id"),
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.session.add(task)
    db.session.flush()
    db.session.add(
        TaskActionLog(
            site_id=actor.site_id,
            task_id=task.id,
            actor_id=actor.id,
            action="create",
            note=payload.get("note", ""),
        )
    )
    log_action(actor.id, "tasks.create", "tasks", f"task={task.id}; title={task.title}")
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError("Invalid task payload") from exc

    if task.assignee_id and task.assignee_id != actor.id:
        push_notification(
            actor,
            task.assignee,
            "task.updated",
            "You have a new task",
            f"Task #{task.id}: {task.title}",
            limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
        )
    return task


def create_task_from_event(
    actor,
    title,
    description,
    source_event_type,
    source_ref,
    assignee_id=None,
    priority="medium",
):
    payload = {
        "title": title,
        "description": description,
        "source_event_type": source_event_type,
        "source_ref": source_ref,
        "priority": priority,
        "assignee_id": assignee_id,
    }
    return create_task(actor, payload)


def assign_task(actor, task, assignee, note=""):
    if task.site_id != actor.site_id or assignee.site_id != actor.site_id:
        raise ValueError("Forbidden")
    task.assignee_id = assignee.id
    task.updated_by_id = actor.id
    db.session.add(task)
    db.session.add(
        TaskActionLog(
            site_id=actor.site_id,
            task_id=task.id,
            actor_id=actor.id,
            action="assign",
            note=note,
        )
    )
    log_action(
        actor.id, "tasks.assign", "tasks", f"task={task.id}; assignee={assignee.id}"
    )
    db.session.commit()
    push_notification(
        actor,
        assignee,
        "task.updated",
        "You have been assigned a task",
        f"Task #{task.id}: {task.title}",
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    return task


def update_task_status(actor, task, status, note=""):
    if task.site_id != actor.site_id:
        raise ValueError("Forbidden")
    if status not in VALID_STATUSES:
        raise ValueError("Invalid status")
    task.status = status
    task.updated_by_id = actor.id
    db.session.add(task)
    db.session.add(
        TaskActionLog(
            site_id=actor.site_id,
            task_id=task.id,
            actor_id=actor.id,
            action="status",
            note=f"{status} {note}".strip(),
        )
    )
    log_action(actor.id, "tasks.status", "tasks", f"task={task.id}; status={status}")
    db.session.commit()
    return task


def add_task_note(actor, task, note):
    if task.site_id != actor.site_id:
        raise ValueError("Forbidden")
    db.session.add(
        TaskActionLog(
            site_id=actor.site_id,
            task_id=task.id,
            actor_id=actor.id,
            action="note",
            note=note,
        )
    )
    log_action(actor.id, "tasks.note", "tasks", f"task={task.id}")
    db.session.commit()


def parse_due_at(raw_value):
    if not raw_value:
        return None
    try:
        return datetime.strptime(raw_value, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise ValueError("Invalid due_at format, expected YYYY-MM-DDTHH:MM") from exc


def _parse_positive_int(raw_value, field_name, default=1):
    try:
        value = int(default if raw_value in (None, "") else raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {field_name}") from exc
    if value <= 0:
        raise ValueError(f"Invalid {field_name}")
    return value


def _task_sort_expression(sort_by, sort_dir):
    priority_rank = case(
        (TaskItem.priority == "high", 3),
        (TaskItem.priority == "medium", 2),
        (TaskItem.priority == "low", 1),
        else_=0,
    )
    columns = {
        "id": TaskItem.id,
        "status": TaskItem.status,
        "priority": priority_rank,
        "due_at": TaskItem.due_at,
        "created_at": TaskItem.created_at,
        "updated_at": TaskItem.updated_at,
    }
    col = columns.get(sort_by, TaskItem.id)
    if sort_dir == "asc":
        return col.asc()
    return desc(col)
