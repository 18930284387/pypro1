from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
import hashlib
import secrets
from sqlalchemy.exc import IntegrityError

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import (
    ArbitrationRecord,
    Dispute,
    DisputeStatement,
    Review,
    ReviewDimension,
    ReviewLike,
    ReviewReport,
    Trainee,
    User,
)
from ..permissions import has_permission
from ..security import get_client_ip
from ..services.audit_service import log_action
from ..services.file_service import save_attachment
from ..services.notification_service import broadcast_notification, push_notification
from ..services.review_service import (
    check_public_ip_rate_limit,
    create_review,
    moderate_review,
)
from ..services.task_service import create_task_from_event
from ..site_scope import apply_site_scope, same_site

reviews_bp = Blueprint("reviews", __name__, url_prefix="/reviews")


def _review_form_context(actor):
    trainee_query = Trainee.query
    instructor_query = User.query.filter_by(
        site_id=actor.site_id if actor else 1,
        role="Instructor",
        is_active=True,
    )

    if actor:
        trainee_query = trainee_query.filter_by(site_id=actor.site_id)

    trainee_query = trainee_query.filter(Trainee.instructor_id.isnot(None))

    if (
        actor
        and has_permission(actor, "trainees.view_self")
        and not has_permission(actor, "trainees.view_all")
    ):
        trainee_query = trainee_query.filter_by(instructor_id=actor.id)
        instructor_query = instructor_query.filter_by(id=actor.id)

    dimensions = (
        ReviewDimension.query.filter_by(is_enabled=True)
        .order_by(ReviewDimension.id.asc())
        .all()
    )
    return {
        "trainees": trainee_query.order_by(Trainee.id.desc()).limit(200).all(),
        "instructors": instructor_query.order_by(User.id.asc()).all(),
        "dimensions": dimensions,
    }


def _parse_id_field(field_name):
    raw = (request.form.get(field_name) or "").strip()
    if not raw:
        raise ValueError(f"missing {field_name}")
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"invalid {field_name}") from exc
    if value <= 0:
        raise ValueError(f"invalid {field_name}")
    return value


def _resolve_instructor_id(trainee_id):
    raw_instructor = (request.form.get("instructor_id") or "").strip()
    if raw_instructor:
        try:
            value = int(raw_instructor)
        except ValueError as exc:
            raise ValueError("invalid instructor_id") from exc
        if value <= 0:
            raise ValueError("invalid instructor_id")
        return value

    raw_fallback = (request.form.get("fallback_instructor_id") or "").strip()
    if raw_fallback:
        try:
            value = int(raw_fallback)
        except ValueError as exc:
            raise ValueError("invalid instructor_id") from exc
        if value <= 0:
            raise ValueError("invalid instructor_id")
        return value

    trainee = db.session.get(Trainee, trainee_id)
    if trainee and trainee.instructor_id:
        return trainee.instructor_id

    raise ValueError("missing instructor_id")


def _parse_score_field(field_name, default="5"):
    raw = (request.form.get(field_name, default) or "").strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"invalid score: {field_name}") from exc
    if value < 1 or value > 5:
        raise ValueError(f"score out of range: {field_name}")
    return value


def _public_identity_key(submit_token):
    client_ip = (get_client_ip() or "").strip()
    user_agent = (request.headers.get("User-Agent") or "").strip().lower()
    seed = f"{submit_token}|{client_ip}|{user_agent}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return digest[:24], client_ip


def _is_valid_public_submit_token(site_id, token):
    token = (token or "").strip()
    if not token:
        return False
    site_tokens = current_app.config.get("PUBLIC_REVIEW_SITE_TOKENS") or {}
    site_token = (site_tokens.get(str(site_id)) or "").strip()
    if site_token:
        return token == site_token
    if not current_app.config.get("ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN", False):
        return False
    fallback = (current_app.config.get("PUBLIC_REVIEW_SUBMIT_TOKEN") or "").strip()
    if not fallback:
        return False
    return token == fallback


@reviews_bp.get("")
@login_required
def list_reviews():
    if has_permission(g.current_user, "reviews.view_all"):
        q = apply_site_scope(Review.query, Review, g.current_user)
    elif g.current_user.role == "Instructor" and has_permission(
        g.current_user, "reviews.create"
    ):
        q = apply_site_scope(Review.query, Review, g.current_user).filter_by(
            instructor_id=g.current_user.id
        )
    elif g.current_user.role == "Customer" and has_permission(
        g.current_user, "reviews.create"
    ):
        q = apply_site_scope(Review.query, Review, g.current_user).filter_by(
            author_id=g.current_user.id
        )
    else:
        return "Forbidden", 403

    reviews = q.order_by(Review.id.desc()).limit(200).all()
    review_ids = [r.id for r in reviews]
    disputes = (
        apply_site_scope(Dispute.query, Dispute, g.current_user)
        .filter(Dispute.review_id.in_(review_ids))
        .order_by(Dispute.id.desc())
        .all()
        if review_ids
        else []
    )
    latest_dispute_by_review = {}
    for dispute in disputes:
        latest_dispute_by_review.setdefault(dispute.review_id, dispute)
    return render_template(
        "reviews/list.html",
        reviews=reviews,
        latest_dispute_by_review=latest_dispute_by_review,
    )


@reviews_bp.get("/new")
@login_required
@permission_required("reviews.create")
def new_review_form():
    return render_template("reviews/form.html", **_review_form_context(g.current_user))


@reviews_bp.post("")
@login_required
@permission_required("reviews.create")
def create_review_route():
    form_context = _review_form_context(g.current_user)
    dimensions = form_context["dimensions"]
    enabled_keys = {d.key for d in dimensions}

    def score_of(key, default=None):
        raw = request.form.get(key)
        if raw in (None, ""):
            if default is not None:
                return default
            raise ValueError(f"missing score: {key}")
        val = int(raw)
        if val < 1 or val > 5:
            raise ValueError(f"score out of range: {key}")
        return val

    try:
        professionalism = score_of(
            "professionalism",
            default=5 if "professionalism" not in enabled_keys else None,
        )
        punctuality = score_of(
            "punctuality", default=5 if "punctuality" not in enabled_keys else None
        )
        vehicle_condition = score_of(
            "vehicle_condition",
            default=5 if "vehicle_condition" not in enabled_keys else None,
        )
        if "overall_score" in enabled_keys:
            overall_score = score_of("overall_score")
        else:
            components = []
            if "professionalism" in enabled_keys:
                components.append(professionalism)
            if "punctuality" in enabled_keys:
                components.append(punctuality)
            if "vehicle_condition" in enabled_keys:
                components.append(vehicle_condition)
            overall_score = (
                round(sum(components) / len(components)) if components else 5
            )
    except ValueError as exc:
        flash(str(exc), "error")
        return render_template("reviews/form.html", **form_context), 400

    try:
        trainee_id = _parse_id_field("trainee_id")
        payload = {
            "trainee_id": trainee_id,
            "instructor_id": _resolve_instructor_id(trainee_id),
            "professionalism": professionalism,
            "punctuality": punctuality,
            "vehicle_condition": vehicle_condition,
            "overall_score": overall_score,
            "content": request.form.get("content", ""),
            "author_context": "internal",
        }
        review = create_review(g.current_user, payload)
    except (PermissionError, ValueError) as exc:
        flash(str(exc), "error")
        return render_template("reviews/form.html", **form_context), 400

    image = request.files.get("image")
    if image and image.filename:
        try:
            attachment = save_attachment(
                image,
                "review",
                review.id,
                1,
                site_id=g.current_user.site_id,
            )
            attachment.created_by_id = g.current_user.id
            attachment.updated_by_id = g.current_user.id
            db.session.add(attachment)
            db.session.commit()
        except ValueError as exc:
            flash(str(exc), "error")

    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.get("/public")
def public_review_form():
    return render_template("reviews/public_form.html")


@reviews_bp.post("/public")
def public_review_submit():
    submit_token = (request.form.get("submit_token") or "").strip()
    configured_global_token = (
        current_app.config.get("PUBLIC_REVIEW_SUBMIT_TOKEN") or ""
    ).strip()
    configured_site_tokens = current_app.config.get("PUBLIC_REVIEW_SITE_TOKENS") or {}
    if not configured_global_token and not configured_site_tokens:
        return "Public review channel disabled", 403

    try:
        trainee_id = _parse_id_field("trainee_id")
        instructor_id = _parse_id_field("instructor_id")
    except ValueError:
        return "Bad Request", 400
    customer_key = (request.form.get("customer_key") or "").strip()
    if not customer_key:
        return "Bad Request", 400
    identity_key, client_ip = _public_identity_key(submit_token)

    trainee = db.session.get(Trainee, trainee_id)
    instructor = db.session.get(User, instructor_id)
    if not trainee or not instructor or trainee.site_id != instructor.site_id:
        return "Forbidden", 403

    if not _is_valid_public_submit_token(trainee.site_id, submit_token):
        return "Forbidden", 403

    if not check_public_ip_rate_limit(client_ip, site_id=trainee.site_id):
        return "Rate limit exceeded", 429

    username = f"customer_{identity_key}_s{trainee.site_id}"
    customer = User.query.filter_by(username=username).first()
    if not customer:
        customer = User(
            username=username,
            full_name=f"Customer {customer_key[:20]}",
            role="Customer",
            site_id=trainee.site_id,
            is_active=True,
            created_by_id=None,
            updated_by_id=None,
        )
        customer.set_password(f"Customer@{secrets.token_urlsafe(12)}8!")
        db.session.add(customer)
        db.session.flush()

    try:
        payload = {
            "trainee_id": trainee_id,
            "instructor_id": instructor_id,
            "professionalism": _parse_score_field("professionalism"),
            "punctuality": _parse_score_field("punctuality"),
            "vehicle_condition": _parse_score_field("vehicle_condition"),
            "overall_score": _parse_score_field("overall_score"),
            "content": request.form.get("content", ""),
            "author_context": "public",
        }
        create_review(customer, payload)
        log_action(
            customer.id,
            "reviews.public.submit",
            "reviews",
            f"identity={identity_key}; trainee={trainee_id}; instructor={instructor_id}",
        )
        db.session.commit()
    except (PermissionError, ValueError) as exc:
        db.session.rollback()
        return str(exc), 400
    return "Submitted", 201


@reviews_bp.post("/<int:review_id>/like")
@login_required
def like_review(review_id):
    if not has_permission(g.current_user, "reviews.engage"):
        return "Forbidden", 403
    review = db.session.get(Review, review_id)
    if not review or not same_site(review, g.current_user):
        return "Not Found", 404

    exists = ReviewLike.query.filter_by(
        review_id=review_id, user_id=g.current_user.id
    ).first()
    if not exists:
        try:
            db.session.add(
                ReviewLike(
                    site_id=g.current_user.site_id,
                    review_id=review_id,
                    user_id=g.current_user.id,
                )
            )
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.post("/<int:review_id>/report")
@login_required
def report_review(review_id):
    if not has_permission(g.current_user, "reviews.engage"):
        return "Forbidden", 403
    review = db.session.get(Review, review_id)
    if not review or not same_site(review, g.current_user):
        return "Not Found", 404

    reason = request.form.get("reason", "inappropriate")
    db.session.add(
        ReviewReport(
            site_id=g.current_user.site_id,
            review_id=review.id,
            reporter_id=g.current_user.id,
            reason=reason,
            created_by_id=g.current_user.id,
            updated_by_id=g.current_user.id,
        )
    )
    log_action(g.current_user.id, "reviews.report", "reviews", f"review={review_id}")
    db.session.commit()
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.post("/<int:review_id>/moderate")
@login_required
@permission_required("reviews.moderate")
def moderate(review_id):
    review = db.session.get(Review, review_id)
    if not review or not same_site(review, g.current_user):
        return "Not Found", 404
    action = request.form["action"]
    reason = request.form.get("reason", "manual")
    try:
        moderate_review(g.current_user, review, action, reason)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("reviews.list_reviews"))

    author = db.session.get(User, review.author_id)
    if author:
        push_notification(
            g.current_user,
            author,
            "document.reviewed",
            "Review content moderated",
            f"Your review #{review.id} has been moderated. Result: {action}.",
            limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
        )
        create_task_from_event(
            g.current_user,
            "Handle review moderation result",
            f"Review #{review.id} was moderated as {action}. If you disagree, you can open a dispute.",
            "document.reviewed",
            f"review:{review.id}",
            assignee_id=author.id,
            priority="medium",
        )
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.post("/disputes")
@login_required
def create_dispute():
    raw_review_id = (request.form.get("review_id") or "").strip()
    try:
        review_id = int(raw_review_id)
    except ValueError:
        return "Bad Request", 400

    review = db.session.get(Review, review_id)
    if not review or not same_site(review, g.current_user):
        return "Not Found", 404
    can_moderate = has_permission(g.current_user, "reviews.moderate")
    is_related_user = g.current_user.id in {review.author_id, review.instructor_id}
    if not can_moderate and not is_related_user:
        return "Forbidden", 403

    statement = (request.form.get("statement") or "").strip()
    if not statement:
        return "Bad Request", 400

    dispute = Dispute(
        site_id=g.current_user.site_id,
        review_id=review_id,
        statement=statement,
        status="open",
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    db.session.add(dispute)
    db.session.flush()

    evidence = request.files.get("evidence")
    if evidence and evidence.filename:
        try:
            attachment = save_attachment(
                evidence,
                "dispute",
                dispute.id,
                1,
                site_id=g.current_user.site_id,
            )
            attachment.created_by_id = g.current_user.id
            attachment.updated_by_id = g.current_user.id
            db.session.add(attachment)
        except ValueError as exc:
            flash(str(exc), "error")

    db.session.commit()
    broadcast_notification(
        g.current_user,
        "dispute.assigned",
        "Dispute created",
        f"Dispute #{dispute.id} is created and waiting for moderation.",
        roles=["Admin", "Auditor"],
        limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
    )
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.post("/disputes/<int:dispute_id>/statements")
@login_required
def add_dispute_statement(dispute_id):
    dispute = db.session.get(Dispute, dispute_id)
    if not dispute or not same_site(dispute, g.current_user):
        return "Not Found", 404
    review = db.session.get(Review, dispute.review_id)
    can_moderate = has_permission(g.current_user, "reviews.moderate")
    is_related_user = review and g.current_user.id in {
        review.author_id,
        review.instructor_id,
        dispute.created_by_id,
    }
    if not can_moderate and not is_related_user:
        return "Forbidden", 403
    content = (request.form.get("content") or "").strip()
    if not content:
        flash("Statement content is required", "error")
        return redirect(url_for("reviews.list_reviews"))
    db.session.add(
        DisputeStatement(
            site_id=g.current_user.site_id,
            dispute_id=dispute_id,
            content=content,
            created_by_id=g.current_user.id,
            updated_by_id=g.current_user.id,
        )
    )
    db.session.commit()
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.post("/disputes/<int:dispute_id>/arbitrate")
@login_required
@permission_required("reviews.moderate")
def arbitrate(dispute_id):
    dispute = db.session.get(Dispute, dispute_id)
    if not dispute or not same_site(dispute, g.current_user):
        return "Not Found", 404
    dispute.status = "closed"
    dispute.updated_by_id = g.current_user.id
    record = ArbitrationRecord(
        site_id=g.current_user.site_id,
        dispute_id=dispute_id,
        decision=request.form["decision"],
        notes=request.form.get("notes", ""),
        created_by_id=g.current_user.id,
        updated_by_id=g.current_user.id,
    )
    db.session.add(record)
    db.session.commit()
    owner = db.session.get(User, dispute.created_by_id)
    if owner:
        push_notification(
            g.current_user,
            owner,
            "dispute.handled",
            "Dispute resolution available",
            f"Dispute #{dispute.id} has been arbitrated. Decision: {record.decision}.",
            limit_per_hour=current_app.config["NOTIFICATION_LIMIT_PER_HOUR"],
        )
        create_task_from_event(
            g.current_user,
            "Confirm dispute arbitration result",
            f"Dispute #{dispute.id} was arbitrated as {record.decision}. Please confirm and archive it.",
            "dispute.handled",
            f"dispute:{dispute.id}",
            assignee_id=owner.id,
            priority="high",
        )
    return redirect(url_for("reviews.list_reviews"))


@reviews_bp.get("/dimensions")
@login_required
@permission_required("reviews.moderate")
def dimensions_config():
    dimensions = ReviewDimension.query.order_by(ReviewDimension.id.asc()).all()
    return render_template("reviews/dimensions.html", dimensions=dimensions)


@reviews_bp.post("/dimensions")
@login_required
@permission_required("reviews.moderate")
def update_dimensions_config():
    dimensions = ReviewDimension.query.order_by(ReviewDimension.id.asc()).all()
    for d in dimensions:
        d.is_enabled = request.form.get(f"dim_{d.id}") == "on"
    db.session.commit()
    flash("Review dimensions updated.", "success")
    return redirect(url_for("reviews.dimensions_config"))
