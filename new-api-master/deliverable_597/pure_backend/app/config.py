import json
import os
from pathlib import Path


def _env_bool(name, default=False):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_csv(name, default=""):
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _env_json_object(name, default="{}"):
    raw = os.getenv(name, default)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {str(k): str(v).strip() for k, v in value.items() if str(v).strip()}


BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"
UPLOAD_DIR = INSTANCE_DIR / "uploads"
EXPORT_DIR = INSTANCE_DIR / "exports"


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{(INSTANCE_DIR / 'app.db').as_posix()}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_DIR = UPLOAD_DIR
    EXPORT_DIR = EXPORT_DIR

    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 2 * 60 * 60

    BOOTSTRAP_ADMIN_USERNAME = os.getenv("BOOTSTRAP_ADMIN_USERNAME")
    BOOTSTRAP_ADMIN_FULL_NAME = os.getenv("BOOTSTRAP_ADMIN_FULL_NAME")
    BOOTSTRAP_ADMIN_PASSWORD = os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
    DEMO_DEFAULT_PASSWORD = os.getenv("DEMO_DEFAULT_PASSWORD")

    PERMANENT_SESSION_LIFETIME_MINUTES = 30
    LOGIN_MAX_FAILS = 5
    LOGIN_LOCK_MINUTES = 15

    MAX_CONTENT_LENGTH = 10 * 1024 * 1024
    ALLOWED_ATTACHMENT_EXTENSIONS = {"jpg", "jpeg", "png", "pdf"}

    SENSITIVE_WORDS_FILE = BASE_DIR / "data" / "sensitive_words.txt"
    REVIEW_RATE_LIMIT_PER_HOUR = 3
    PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR = int(
        os.getenv("PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR", "12")
    )
    NOTIFICATION_LIMIT_PER_HOUR = 5
    DEDUPE_SIMILARITY_THRESHOLD = 0.92
    PUBLIC_REVIEW_SUBMIT_TOKEN = os.getenv("PUBLIC_REVIEW_SUBMIT_TOKEN", "")
    PUBLIC_REVIEW_SITE_TOKENS = _env_json_object("PUBLIC_REVIEW_SITE_TOKENS", "{}")
    ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN = _env_bool(
        "ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN", default=False
    )
    GLOBAL_GOVERNANCE_SITE_ID = int(os.getenv("GLOBAL_GOVERNANCE_SITE_ID", "1"))
    TRUST_PROXY_HEADERS = _env_bool("TRUST_PROXY_HEADERS", default=False)
    TRUSTED_PROXY_CIDRS = _env_csv("TRUSTED_PROXY_CIDRS", default="")
    TRUSTED_CLIENT_IP_HEADER = os.getenv("TRUSTED_CLIENT_IP_HEADER", "X-Forwarded-For")
