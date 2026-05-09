from datetime import datetime

from flask import (
    Blueprint,
    Response,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy.exc import IntegrityError

from ..decorators import login_required, permission_required
from ..extensions import db
from ..models import (
    Attachment,
    DuplicateDecision,
    ImportRowError,
    Location,
    MonthlyClosure,
    Transaction,
    TransactionVersion,
    User,
)
from ..services.export_service import transactions_csv_content
from ..services.file_service import save_attachment
from ..services.finance_service import (
    FinanceImportValidationError,
    InvalidMergeTargetError,
    close_month,
    create_transaction,
    duplicate_candidates,
    confirm_import_batch,
    preview_import,
    resolve_merge_target,
    reverse_transaction,
    update_transaction,
    void_transaction,
)
from ..site_scope import apply_site_scope, same_site

finance_bp = Blueprint("finance", __name__, url_prefix="/finance")


def _log_route_error(action, exc):
    actor = getattr(g, "current_user", None)
    current_app.logger.warning(
        "route_error action=%s site_id=%s user_id=%s error=%s",
        action,
        getattr(actor, "site_id", None),
        getattr(actor, "id", None),
        str(exc),
    )


def _resolve_duplicate_decision(default="keep"):
    if "dedupe_confirmed" in request.form:
        raise ValueError(
            "dedupe_confirmed is not supported; use dedupe_decision or duplicate_decision"
        )

    decision = (request.form.get("dedupe_decision") or "").strip().lower()
    if not decision:
        decision = (request.form.get("duplicate_decision") or "").strip().lower()
    if decision:
        return decision
    return default


@finance_bp.get("")
@login_required
@permission_required("finance.view")
def list_transactions():
    txs = (
        apply_site_scope(Transaction.query, Transaction, g.current_user)
        .order_by(Transaction.id.desc())
        .limit(200)
        .all()
    )
    closures = (
        apply_site_scope(MonthlyClosure.query, MonthlyClosure, g.current_user)
        .order_by(MonthlyClosure.id.desc())
        .limit(30)
        .all()
    )
    return render_template("finance/list.html", transactions=txs, closures=closures)


@finance_bp.get("/new")
@login_required
@permission_required("finance.create")
def new_tx_form():
    locations = (
        apply_site_scope(Location.query, Location, g.current_user)
        .order_by(Location.name.asc())
        .all()
    )
    handlers = User.query.filter(
        User.site_id == g.current_user.site_id,
        User.role.in_(["Admin", "Staff"]),
        User.is_active.is_(True),
    ).all()
    return render_template(
        "finance/form.html",
        tx=None,
        locations=locations,
        handlers=handlers,
        versions=[],
    )


@finance_bp.post("")
@login_required
@permission_required("finance.create")
def create_tx():
    try:
        payload = {
            "tx_type": request.form["tx_type"],
            "payer_payee": request.form["payer_payee"],
            "amount": request.form["amount"],
            "tx_date": datetime.strptime(request.form["tx_date"], "%Y-%m-%d").date(),
            "location_id": int(request.form["location_id"]),
            "handler_id": int(request.form["handler_id"]),
            "payment_method": request.form["payment_method"],
            "category": request.form["category"],
            "description": request.form.get("description", ""),
        }

        exact, similar = duplicate_candidates(payload, site_id=g.current_user.site_id)
        dedupe_decision = _resolve_duplicate_decision(default="")
        merge_target_raw = (request.form.get("merge_target_tx_id") or "").strip()
        merge_target_tx_id = None
        if dedupe_decision == "merge" and not (exact or similar):
            raise ValueError("merge decision requires duplicate candidates")
        if exact or similar:
            if dedupe_decision not in {"keep", "merge"}:
                flash(
                    "Duplicate candidates detected. Please choose keep or merge before creating the transaction.",
                    "error",
                )
                return redirect(url_for("finance.new_tx_form"))
            if dedupe_decision == "merge" and not merge_target_raw:
                flash(
                    "merge target transaction id is required for merge decision.",
                    "error",
                )
                return redirect(url_for("finance.new_tx_form"))
            if dedupe_decision == "merge":
                merge_target = resolve_merge_target(g.current_user, merge_target_raw)
                merge_target_tx_id = merge_target.id
                db.session.add(
                    DuplicateDecision(
                        site_id=g.current_user.site_id,
                        context="create",
                        decision="merge",
                        operator_id=g.current_user.id,
                        target_tx_id=merge_target_tx_id,
                        transaction_id=None,
                    )
                )
                db.session.commit()
                flash(
                    f"Merged into existing transaction #{merge_target_tx_id}; no new transaction was created.",
                    "success",
                )
                return redirect(url_for("finance.list_transactions"))

        tx = create_transaction(g.current_user, payload, commit=False)
        if exact or similar:
            target_tx_id = None
            if dedupe_decision == "merge":
                target_tx_id = merge_target_tx_id
            elif exact:
                target_tx_id = exact[0].id
            db.session.add(
                DuplicateDecision(
                    site_id=g.current_user.site_id,
                    context="create",
                    decision=dedupe_decision,
                    operator_id=g.current_user.id,
                    target_tx_id=target_tx_id,
                    transaction_id=tx.id,
                )
            )
        f = request.files.get("attachment")
        if f and f.filename:
            attachment = save_attachment(
                f,
                "transaction",
                tx.id,
                tx.version,
                site_id=g.current_user.site_id,
            )
            attachment.created_by_id = g.current_user.id
            attachment.updated_by_id = g.current_user.id
            db.session.add(attachment)
        db.session.commit()
    except (ValueError, TypeError, KeyError) as exc:
        db.session.rollback()
        _log_route_error("finance.create", exc)
        flash(str(exc), "error")
        return redirect(url_for("finance.new_tx_form"))

    return redirect(url_for("finance.list_transactions"))


@finance_bp.get("/<int:tx_id>/edit")
@login_required
@permission_required("finance.edit")
def edit_tx_form(tx_id):
    tx = db.session.get(Transaction, tx_id)
    if not tx:
        return "Not Found", 404
    if not same_site(tx, g.current_user):
        return "Forbidden", 403
    locations = (
        apply_site_scope(Location.query, Location, g.current_user)
        .order_by(Location.name.asc())
        .all()
    )
    handlers = User.query.filter(
        User.site_id == g.current_user.site_id,
        User.role.in_(["Admin", "Staff"]),
        User.is_active.is_(True),
    ).all()
    versions = (
        TransactionVersion.query.filter_by(transaction_id=tx.id)
        .order_by(TransactionVersion.id.desc())
        .all()
    )
    attachments = (
        Attachment.query.filter_by(entity_type="transaction", entity_id=tx.id)
        .order_by(Attachment.id.desc())
        .all()
    )
    return render_template(
        "finance/form.html",
        tx=tx,
        locations=locations,
        handlers=handlers,
        versions=versions,
        attachments=attachments,
    )


@finance_bp.post("/<int:tx_id>")
@login_required
@permission_required("finance.edit")
def update_tx(tx_id):
    tx = db.session.get(Transaction, tx_id)
    if not tx:
        return "Not Found", 404
    if not same_site(tx, g.current_user):
        return "Forbidden", 403

    try:
        payload = {
            "tx_type": request.form["tx_type"],
            "payer_payee": request.form["payer_payee"],
            "amount": request.form["amount"],
            "tx_date": datetime.strptime(request.form["tx_date"], "%Y-%m-%d").date(),
            "location_id": int(request.form["location_id"]),
            "handler_id": int(request.form["handler_id"]),
            "payment_method": request.form["payment_method"],
            "category": request.form["category"],
            "description": request.form.get("description", ""),
        }
        tx = update_transaction(
            g.current_user,
            tx,
            payload,
            request.form.get("reason", "manual update"),
            commit=False,
        )

        f = request.files.get("attachment")
        if f and f.filename:
            attachment = save_attachment(
                f,
                "transaction",
                tx.id,
                tx.version,
                site_id=g.current_user.site_id,
            )
            attachment.created_by_id = g.current_user.id
            attachment.updated_by_id = g.current_user.id
            db.session.add(attachment)
        db.session.commit()
    except (ValueError, TypeError, KeyError) as exc:
        db.session.rollback()
        _log_route_error("finance.update", exc)
        flash(str(exc), "error")
        return redirect(url_for("finance.edit_tx_form", tx_id=tx_id))

    return redirect(url_for("finance.list_transactions"))


@finance_bp.post("/<int:tx_id>/void")
@login_required
@permission_required("finance.void")
def void_tx(tx_id):
    tx = db.session.get(Transaction, tx_id)
    if not tx:
        return "Not Found", 404
    if not same_site(tx, g.current_user):
        return "Forbidden", 403
    try:
        void_transaction(g.current_user, tx, request.form["reason"])
    except (ValueError, TypeError, KeyError) as exc:
        _log_route_error("finance.void", exc)
        flash(str(exc), "error")
    return redirect(url_for("finance.list_transactions"))


@finance_bp.post("/<int:tx_id>/reverse")
@login_required
@permission_required("finance.void")
def reverse_tx(tx_id):
    tx = db.session.get(Transaction, tx_id)
    if not tx:
        return "Not Found", 404
    if not same_site(tx, g.current_user):
        return "Forbidden", 403
    try:
        reverse_transaction(g.current_user, tx, request.form.get("reason", ""))
    except (ValueError, TypeError, KeyError) as exc:
        _log_route_error("finance.reverse", exc)
        flash(str(exc), "error")
    return redirect(url_for("finance.list_transactions"))


@finance_bp.post("/close-month")
@login_required
@permission_required("finance.close_month")
def close_month_route():
    try:
        close_month(
            g.current_user,
            int(request.form["year"]),
            int(request.form["month"]),
            int(request.form["location_id"]),
        )
    except (ValueError, TypeError, KeyError) as exc:
        _log_route_error("finance.close_month", exc)
        return str(exc), 400
    return redirect(url_for("finance.list_transactions"))


@finance_bp.post("/import/preview")
@login_required
@permission_required("finance.import")
def import_preview_route():
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Please choose a file first.", "error")
        return redirect(url_for("finance.list_transactions"))

    try:
        batch = preview_import(g.current_user, f.filename, f.read())
    except (ValueError, TypeError, KeyError) as exc:
        _log_route_error("finance.import_preview", exc)
        flash(str(exc), "error")
        return redirect(url_for("finance.list_transactions"))

    rows = (
        ImportRowError.query.filter_by(
            batch_id=batch.id, site_id=g.current_user.site_id
        )
        .order_by(ImportRowError.row_number.asc())
        .all()
    )
    errors = [(r.row_number, r.error_message) for r in rows]
    return render_template("finance/_import_preview.html", batch=batch, errors=errors)


@finance_bp.post("/import/confirm")
@login_required
@permission_required("finance.import")
def import_confirm_route():
    try:
        result = confirm_import_batch(
            g.current_user,
            int(request.form["batch_id"]),
            duplicate_decision=_resolve_duplicate_decision(default="keep"),
            merge_target_tx_id=(request.form.get("merge_target_tx_id") or None),
        )
    except InvalidMergeTargetError as exc:
        db.session.rollback()
        _log_route_error("finance.import_confirm_invalid_merge", exc)
        return jsonify({"error": str(exc), "code": "invalid_merge_target"}), 422
    except (FinanceImportValidationError, ValueError, TypeError, KeyError) as exc:
        db.session.rollback()
        _log_route_error("finance.import_confirm_invalid_request", exc)
        return jsonify({"error": str(exc), "code": "invalid_request"}), 400
    except IntegrityError as exc:
        db.session.rollback()
        _log_route_error("finance.import_confirm_integrity_error", exc)
        return (
            jsonify(
                {
                    "error": "Import confirm failed due to invalid merge target reference",
                    "code": "integrity_error",
                }
            ),
            422,
        )

    batch = result["batch"]
    rows = (
        ImportRowError.query.filter_by(
            batch_id=batch.id, site_id=g.current_user.site_id
        )
        .order_by(ImportRowError.row_number.asc())
        .all()
    )
    errors = [(r.row_number, r.error_message) for r in rows]
    return render_template(
        "finance/_import_preview.html", batch=batch, errors=errors, result=result
    )


@finance_bp.post("/dedupe-check")
@login_required
@permission_required("finance.create")
def dedupe_check_route():
    try:
        payload = {
            "payer_payee": request.form["payer_payee"],
            "amount": request.form["amount"],
            "tx_date": request.form["tx_date"],
            "location_id": request.form["location_id"],
            "payment_method": request.form["payment_method"],
        }
        exact, similar = duplicate_candidates(payload, site_id=g.current_user.site_id)
    except (ValueError, TypeError, KeyError) as exc:
        _log_route_error("finance.dedupe_check", exc)
        if request.headers.get("HX-Request"):
            return f"<span class='muted'>{exc}</span>", 400
        return jsonify({"error": str(exc)}), 400

    if request.headers.get("HX-Request"):
        return render_template(
            "finance/_dupe_result.html",
            dupes=[{"transaction_id": t.id, "score": s} for t, s in similar[:20]],
        )
    return jsonify(
        {
            "exact_count": len(exact),
            "similar": [
                {
                    "id": tx.id,
                    "score": round(score, 3),
                    "payer_payee": tx.payer_payee,
                    "amount": float(tx.amount),
                    "tx_date": tx.tx_date.isoformat(),
                }
                for tx, score in similar[:20]
            ],
        }
    )


@finance_bp.get("/export.csv")
@login_required
@permission_required("finance.view")
def export_csv():
    rows = (
        Transaction.query.filter_by(site_id=g.current_user.site_id)
        .order_by(Transaction.id.desc())
        .all()
    )
    csv_content = transactions_csv_content(rows)
    return Response(
        csv_content,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=transactions.csv"},
    )
