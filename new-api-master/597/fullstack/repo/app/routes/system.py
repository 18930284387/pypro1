from flask import Blueprint, jsonify

system_bp = Blueprint("system", __name__)


@system_bp.get("/healthz")
def healthz():
    return jsonify({"status": "ok"})
