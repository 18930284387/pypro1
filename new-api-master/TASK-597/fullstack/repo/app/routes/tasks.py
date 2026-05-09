from flask import Blueprint, g, redirect, render_template, request, url_for

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import TaskActionLog, TaskItem, User
from ..permissions import has_permission
from ..services.task_service import (
    add_task_note,
    assign_task,
    create_task,
    list_tasks_for_user,
    list_tasks_page_for_user,
    parse_due_at,
    task_filter_options,
    task_status_counts,
    update_task_status,
)

tasks_bp = Blueprint("tasks", __name__, url_prefix="/tasks")


@tasks_bp.get("")
@login_required
@permission_required("tasks.view")
def list_tasks():
    include_closed = request.args.get("include_closed") == "1"
    filters = _collect_filters(request)
    page = request.args.get("page", "1")
    page_size = request.args.get("page_size", "10")
    sort_by = (request.args.get("sort_by") or "id").strip()
    sort_dir = (request.args.get("sort_dir") or "desc").strip()
    try:
        pagination = list_tasks_page_for_user(
            g.current_user,
            include_closed=include_closed,
            filters=filters,
            page=page,
            page_size=page_size,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
    except ValueError as exc:
        return str(exc), 400
    tasks = pagination["items"]
    assignees = (
        User.query.filter_by(site_id=g.current_user.site_id, is_active=True)
        .order_by(User.full_name.asc())
        .all()
    )
    selected = tasks[0] if tasks else None
    logs = []
    if selected:
        logs = (
            TaskActionLog.query.filter_by(task_id=selected.id)
            .order_by(TaskActionLog.id.desc())
            .limit(100)
            .all()
        )
    filter_options = task_filter_options(g.current_user)
    counts = task_status_counts(g.current_user)

    if request.headers.get("HX-Request"):
        return render_template(
            "tasks/_table.html",
            tasks=tasks,
            pagination=pagination,
            include_closed=include_closed,
            filters=filters,
        )

    return render_template(
        "tasks/list.html",
        tasks=tasks,
        assignees=assignees,
        selected=selected,
        logs=logs,
        include_closed=include_closed,
        filters=filters,
        filter_options=filter_options,
        counts=counts,
        pagination=pagination,
    )


@tasks_bp.get("/<int:task_id>")
@login_required
@permission_required("tasks.view")
def task_detail(task_id):
    task = db.session.get(TaskItem, task_id)
    if not task or task.site_id != g.current_user.site_id:
        return "Not Found", 404
    if (
        not has_permission(g.current_user, "tasks.manage")
        and task.assignee_id != g.current_user.id
        and task.created_by_id != g.current_user.id
    ):
        return "Forbidden", 403
    tasks = list_tasks_for_user(g.current_user, include_closed=True)
    assignees = (
        User.query.filter_by(site_id=g.current_user.site_id, is_active=True)
        .order_by(User.full_name.asc())
        .all()
    )
    logs = (
        TaskActionLog.query.filter_by(task_id=task.id)
        .order_by(TaskActionLog.id.desc())
        .limit(100)
        .all()
    )
    filter_options = task_filter_options(g.current_user)
    counts = task_status_counts(g.current_user)
    return render_template(
        "tasks/list.html",
        tasks=tasks,
        assignees=assignees,
        selected=task,
        logs=logs,
        include_closed=True,
        filters={
            "status": "",
            "priority": "",
            "assignee_id": "",
            "source_event_type": "",
            "q": "",
            "mine_only": "",
        },
        filter_options=filter_options,
        counts=counts,
        pagination={
            "items": tasks,
            "total": len(tasks),
            "page": 1,
            "page_size": max(1, len(tasks)),
            "total_pages": 1,
            "sort_by": "id",
            "sort_dir": "desc",
        },
    )


@tasks_bp.post("")
@login_required
@permission_required("tasks.manage")
def create_task_route():
    assignee_raw = (request.form.get("assignee_id") or "").strip()
    try:
        assignee_id = int(assignee_raw) if assignee_raw else None
    except ValueError:
        return "Bad Request", 400

    try:
        payload = {
            "title": request.form["title"].strip(),
            "description": request.form.get("description", "").strip(),
            "priority": request.form.get("priority", "medium"),
            "assignee_id": assignee_id,
            "due_at": parse_due_at(request.form.get("due_at", "")),
        }
        task = create_task(g.current_user, payload)
    except ValueError as exc:
        return str(exc), 400

    return redirect(url_for("tasks.task_detail", task_id=task.id))


@tasks_bp.post("/<int:task_id>/status")
@login_required
@permission_required("tasks.update")
def update_status(task_id):
    task = db.session.get(TaskItem, task_id)
    if not task or task.site_id != g.current_user.site_id:
        return "Not Found", 404
    if (
        not has_permission(g.current_user, "tasks.manage")
        and task.assignee_id != g.current_user.id
    ):
        return "Forbidden", 403
    try:
        update_task_status(
            g.current_user,
            task,
            request.form["status"],
            request.form.get("note", ""),
        )
    except ValueError as exc:
        return str(exc), 400
    return redirect(url_for("tasks.task_detail", task_id=task.id))


@tasks_bp.post("/<int:task_id>/assign")
@login_required
@permission_required("tasks.manage")
def assign_task_route(task_id):
    task = db.session.get(TaskItem, task_id)
    if not task or task.site_id != g.current_user.site_id:
        return "Not Found", 404
    assignee_raw = (request.form.get("assignee_id") or "").strip()
    try:
        assignee_id = int(assignee_raw)
    except ValueError:
        return "Bad Request", 400

    assignee = db.session.get(User, assignee_id)
    if not assignee or assignee.site_id != g.current_user.site_id:
        return "Not Found", 404
    assign_task(g.current_user, task, assignee, request.form.get("note", ""))
    return redirect(url_for("tasks.task_detail", task_id=task.id))


@tasks_bp.post("/<int:task_id>/notes")
@login_required
@permission_required("tasks.update")
def add_note_route(task_id):
    task = db.session.get(TaskItem, task_id)
    if not task or task.site_id != g.current_user.site_id:
        return "Not Found", 404
    if (
        not has_permission(g.current_user, "tasks.manage")
        and task.assignee_id != g.current_user.id
    ):
        return "Forbidden", 403
    add_task_note(g.current_user, task, request.form["note"].strip())
    return redirect(url_for("tasks.task_detail", task_id=task.id))


def _collect_filters(req):
    return {
        "status": (req.args.get("status") or "").strip(),
        "priority": (req.args.get("priority") or "").strip(),
        "assignee_id": (req.args.get("assignee_id") or "").strip(),
        "source_event_type": (req.args.get("source_event_type") or "").strip(),
        "q": (req.args.get("q") or "").strip(),
        "mine_only": "1" if req.args.get("mine_only") == "1" else "",
    }
