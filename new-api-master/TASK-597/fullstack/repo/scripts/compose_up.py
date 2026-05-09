import secrets
import string
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
ENV_EXAMPLE_PATH = ROOT / ".env.example"

WEAK_SECRET_KEYS = {
    "",
    "dev",
    "development",
    "test",
    "test-secret",
    "secret",
    "changeme",
    "change-this-secret-key-0123456789-abcdef",
    "replace-with-long-random-string",
}

WEAK_PASSWORDS = {
    "",
    "replace-with-strong-password",
    "AdminInit@12345",
    "DemoInit@12345",
    "Bootstrap@55667",
    "DemoPass@55667",
    "password",
    "password123!",
    "changeme123!",
}


def _parse_env(text):
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _render_env(values):
    lines = [f"{k}={v}" for k, v in sorted(values.items())]
    return "\n".join(lines) + "\n"


def _strong_password(length=20):
    alphabet = string.ascii_letters + string.digits
    core = "".join(secrets.choice(alphabet) for _ in range(max(8, length - 2)))
    return f"{core}@9"


def _is_strong_password(value):
    value = (value or "").strip()
    if len(value) < 12:
        return False
    has_digit = any(ch.isdigit() for ch in value)
    has_symbol = any(not ch.isalnum() for ch in value)
    return has_digit and has_symbol


def ensure_env_file():
    base_values = {}
    if ENV_EXAMPLE_PATH.exists():
        base_values.update(_parse_env(ENV_EXAMPLE_PATH.read_text(encoding="utf-8")))
    if ENV_PATH.exists():
        base_values.update(_parse_env(ENV_PATH.read_text(encoding="utf-8")))

    secret_key = (base_values.get("SECRET_KEY") or "").strip()
    if len(secret_key) < 32 or secret_key.lower() in WEAK_SECRET_KEYS:
        base_values["SECRET_KEY"] = secrets.token_urlsafe(48)

    base_values.setdefault("BOOTSTRAP_ADMIN_USERNAME", "bootstrap_admin")
    base_values.setdefault("BOOTSTRAP_ADMIN_FULL_NAME", "Bootstrap Admin")

    admin_password = (base_values.get("BOOTSTRAP_ADMIN_PASSWORD") or "").strip()
    if admin_password in WEAK_PASSWORDS or not _is_strong_password(admin_password):
        base_values["BOOTSTRAP_ADMIN_PASSWORD"] = _strong_password()

    demo_password = (base_values.get("DEMO_DEFAULT_PASSWORD") or "").strip()
    if demo_password in WEAK_PASSWORDS or not _is_strong_password(demo_password):
        base_values["DEMO_DEFAULT_PASSWORD"] = _strong_password()

    ENV_PATH.write_text(_render_env(base_values), encoding="utf-8")


def main():
    ensure_env_file()
    cmd = ["docker", "compose", "up", "--build"]
    cmd.extend(sys.argv[1:])
    raise SystemExit(subprocess.call(cmd, cwd=ROOT))


if __name__ == "__main__":
    main()
