from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import Location, Trainee, TrainingNote, User
from ..permissions import has_permission
from ..services.audit_service import log_action
from ..site_scope import apply_site_scope, same_site

trainees_bp = Blueprint("trainees", __name__, url_prefix="/trainees")


@trainees_bp.get("")
@login_required
def list_trainees():
    q = apply_site_scope(Trainee.query, Trainee, g.current_user)
    if has_permission(g.current_user, "trainees.view_all"):
        pass
    elif has_permission(g.current_user, "trainees.view_self"):
        q = q.filter_by(instructor_id=g.current_user.id)
    else:
        abort(403)

    trainees = q.order_by(Trainee.id.desc()).all()
    return render_template("trainees/list.html", trainees=trainees)


@trainees_bp.get("/new")
@login_required
@permission_required("trainees.edit")
def new_trainee_form():
    instructors = User.query.filter_by(
        site_id=g.current_user.site_id, role="Instructor", is_active=True
    ).all()
    locations = (
        apply_site_scope(Location.query, Location, g.current_user)
        .order_by(Location.name.asc())
        .all()
    )
    return render_template(
        "trainees/form.html", trainee=None, instructors=instructors, locations=locations
    )


@trainees_bp.post("")
@login_required
@permission_required("trainees.edit")
def create_trainee():
    try:
        full_name, phone, instructor_id, location_id = _parse_trainee_form_payload()
    except ValueError:
        return "Bad Request", 400

    trainee = Trainee(
        site_id=g.current_user.site_id,
        full_name=full_name,
        phone=phone,
        instructor_id=instructor_id,
        location_id=location_id,
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    db.session.add(trainee)
    log_action(
        g.current_user.id, "trainees.create", "training", f"trainee={trainee.full_name}"
    )
    db.session.commit()
    return redirect(url_for("trainees.list_trainees"))


@trainees_bp.get("/<int:trainee_id>/edit")
@login_required
@permission_required("trainees.edit")
def edit_trainee_form(trainee_id):
    trainee = db.session.get(Trainee, trainee_id)
    if not trainee or not same_site(trainee, g.current_user):
        return "Not Found", 404
    instructors = User.query.filter_by(
        site_id=g.current_user.site_id, role="Instructor", is_active=True
    ).all()
    locations = (
        apply_site_scope(Location.query, Location, g.current_user)
        .order_by(Location.name.asc())
        .all()
    )
    return render_template(
        "trainees/form.html",
        trainee=trainee,
        instructors=instructors,
        locations=locations,
    )


@trainees_bp.post("/<int:trainee_id>")
@login_required
@permission_required("trainees.edit")
def update_trainee(trainee_id):
    trainee = db.session.get(Trainee, trainee_id)
    if not trainee or not same_site(trainee, g.current_user):
        return "Not Found", 404

    try:
        full_name, phone, instructor_id, location_id = _parse_trainee_form_payload()
    except ValueError:
        return "Bad Request", 400

    old_instructor_id = trainee.instructor_id
    trainee.full_name = full_name
    trainee.phone = phone
    trainee.instructor_id = instructor_id
    trainee.location_id = location_id
    trainee.updated_by_id = g.current_user.id

    log_action(
        g.current_user.id,
        "trainees.update",
        "training",
        f"trainee={trainee.id}; instructor:{old_instructor_id}->{trainee.instructor_id}",
    )
    db.session.commit()
    return redirect(url_for("trainees.trainee_detail", trainee_id=trainee.id))


@trainees_bp.get("/<int:trainee_id>")
@login_required
def trainee_detail(trainee_id):
    trainee = db.session.get(Trainee, trainee_id)
    if not trainee or not same_site(trainee, g.current_user):
        return "Not Found", 404

    can_view_all = has_permission(g.current_user, "trainees.view_all")
    can_view_self = (
        has_permission(g.current_user, "trainees.view_self")
        and trainee.instructor_id == g.current_user.id
    )
    if not can_view_all and not can_view_self:
        abort(403)

    notes = (
        TrainingNote.query.filter_by(trainee_id=trainee_id)
        .order_by(TrainingNote.id.desc())
        .limit(100)
        .all()
    )
    return render_template("trainees/detail.html", trainee=trainee, notes=notes)


@trainees_bp.post("/<int:trainee_id>/notes")
@login_required
@permission_required("trainees.note.create")
def add_note(trainee_id):
    trainee = db.session.get(Trainee, trainee_id)
    if not trainee or not same_site(trainee, g.current_user):
        return "Not Found", 404
    if trainee.instructor_id != g.current_user.id:
        return "Forbidden", 403
    note = TrainingNote(
        site_id=g.current_user.site_id,
        trainee_id=trainee_id,
        instructor_id=g.current_user.id,
        note_type=request.form.get("note_type", "operation"),
        content=request.form["content"],
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    db.session.add(note)
    log_action(
        g.current_user.id, "trainees.note.create", "training", f"trainee={trainee_id}"
    )
    db.session.commit()
    if request.headers.get("HX-Request"):
        notes = (
            TrainingNote.query.filter_by(trainee_id=trainee_id)
            .order_by(TrainingNote.id.desc())
            .limit(100)
            .all()
        )
        return render_template("trainees/_notes.html", notes=notes)
    return redirect(url_for("trainees.trainee_detail", trainee_id=trainee_id))


def _parse_trainee_form_payload():
    full_name = (request.form.get("full_name") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    if not full_name or not phone:
        raise ValueError("missing fields")

    try:
        location_id = int(request.form["location_id"])
    except (KeyError, ValueError) as exc:
        raise ValueError("invalid location_id") from exc
    if location_id <= 0:
        raise ValueError("invalid location_id")

    instructor_raw = (request.form.get("instructor_id") or "").strip()
    if instructor_raw:
        try:
            instructor_id = int(instructor_raw)
        except ValueError as exc:
            raise ValueError("invalid instructor_id") from exc
        if instructor_id <= 0:
            raise ValueError("invalid instructor_id")
        instructor = db.session.get(User, instructor_id)
        if (
            not instructor
            or instructor.site_id != g.current_user.site_id
            or instructor.role != "Instructor"
            or not instructor.is_active
        ):
            raise ValueError("invalid instructor_id")
    else:
        instructor_id = None

    location = db.session.get(Location, location_id)
    if not location or location.site_id != g.current_user.site_id:
        raise ValueError("invalid location_id")

    return full_name, phone, instructor_id, location_id
