from pathlib import Path

from flask import Blueprint, abort, g, send_file

from ..decorators import login_required
from ..extensions import db
from ..models import Attachment
from ..services.file_service import can_download_attachment

files_bp = Blueprint("files", __name__, url_prefix="/files")


@files_bp.get("/attachments/<int:attachment_id>/download")
@login_required
def download_attachment(attachment_id):
    attachment = db.session.get(Attachment, attachment_id)
    if not attachment:
        abort(404)
    if attachment.site_id != g.current_user.site_id:
        abort(403)

    if attachment.entity_type not in {"transaction", "review", "dispute"}:
        abort(403)
    if not can_download_attachment(g.current_user, attachment):
        abort(403)

    path = Path(attachment.stored_path)
    if not path.exists():
        abort(404)

    return send_file(path, as_attachment=True, download_name=attachment.original_name)
