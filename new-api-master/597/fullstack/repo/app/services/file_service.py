import mimetypes
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import current_app
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models import Attachment, Dispute, Review, Transaction
from ..permissions import has_permission


def save_attachment(
    file_obj: FileStorage,
    entity_type: str,
    entity_id: int,
    version: int = 1,
    site_id: int = 1,
):
    if not file_obj or not file_obj.filename:
        raise ValueError("Missing file")

    filename = secure_filename(file_obj.filename)
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in current_app.config["ALLOWED_ATTACHMENT_EXTENSIONS"]:
        raise ValueError("Unsupported file type")

    root = (
        Path(current_app.config["UPLOAD_DIR"])
        / entity_type
        / datetime.utcnow().strftime("%Y%m")
    )
    root.mkdir(parents=True, exist_ok=True)

    stored_name = f"{entity_id}_v{version}_{uuid4().hex}.{ext}"
    stored_path = root / stored_name
    file_obj.save(stored_path)

    mime_type = (
        file_obj.mimetype
        or mimetypes.guess_type(stored_name)[0]
        or "application/octet-stream"
    )
    return Attachment(
        site_id=site_id,
        entity_type=entity_type,
        entity_id=entity_id,
        version=version,
        original_name=filename,
        stored_path=str(stored_path),
        mime_type=mime_type,
        size_bytes=stored_path.stat().st_size,
    )


def can_download_attachment(user, attachment: Attachment):
    if not user or not attachment:
        return False
    if attachment.site_id != user.site_id:
        return False

    if attachment.entity_type == "transaction":
        tx = db.session.get(Transaction, attachment.entity_id)
        return bool(
            tx and tx.site_id == user.site_id and has_permission(user, "finance.view")
        )

    if attachment.entity_type == "review":
        review = db.session.get(Review, attachment.entity_id)
        if not review or review.site_id != user.site_id:
            return False
        if has_permission(user, "reviews.view_all") or has_permission(
            user, "reviews.moderate"
        ):
            return True
        return user.id in {review.author_id, review.instructor_id}

    if attachment.entity_type == "dispute":
        dispute = db.session.get(Dispute, attachment.entity_id)
        if not dispute or dispute.site_id != user.site_id:
            return False
        if has_permission(user, "reviews.view_all") or has_permission(
            user, "reviews.moderate"
        ):
            return True
        review = db.session.get(Review, dispute.review_id)
        if not review or review.site_id != user.site_id:
            return False
        return user.id in {
            dispute.created_by_id,
            review.author_id,
            review.instructor_id,
        }

    return False
