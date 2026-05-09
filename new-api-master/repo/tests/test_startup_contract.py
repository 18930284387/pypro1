import shutil
import subprocess
from pathlib import Path
import time
import urllib.error
import urllib.request

import pytest


ROOT_DIR = Path(__file__).resolve().parents[1]


@pytest.mark.integration
def test_docker_startup_contract_files_are_aligned():
    dockerfile = (ROOT_DIR / "Dockerfile").read_text(encoding="utf-8")
    compose = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
    compose_helper = (ROOT_DIR / "scripts" / "compose_up.py").read_text(
        encoding="utf-8"
    )

    assert "WORKDIR /app" in dockerfile
    assert "python scripts/init_db.py" in dockerfile
    assert (
        "waitress-serve" in dockerfile
        or "gunicorn" in dockerfile
        or "python run.py" in dockerfile
    )
    assert "context: ." in compose
    assert "dockerfile: ./Dockerfile" in compose
    assert "SECRET_KEY: ${SECRET_KEY:-}" not in compose
    assert "BOOTSTRAP_ADMIN_PASSWORD: ${BOOTSTRAP_ADMIN_PASSWORD:-}" not in compose
    assert "DEMO_DEFAULT_PASSWORD: ${DEMO_DEFAULT_PASSWORD:-}" not in compose
    assert "WEAK_SECRET_KEYS" in compose_helper
    assert "WEAK_PASSWORDS" in compose_helper
    assert "change-this-secret-key-0123456789-abcdef" not in compose
    assert "Bootstrap@55667" not in compose
    assert "DemoPass@55667" not in compose


def test_api_spec_dashboard_paths_match_implemented_routes():
    api_spec = (ROOT_DIR.parent / "docs" / "api-spec.md").read_text(encoding="utf-8")

    assert "### GET /api/kpi" in api_spec
    assert "### GET /drilldown/{metric}" in api_spec
    assert "### GET /dashboard/api/kpi" not in api_spec
    assert "### GET /dashboard/drilldown/{metric}" not in api_spec


@pytest.mark.integration
def test_docker_compose_config_and_build_if_available():
    if shutil.which("docker") is None:
        pytest.skip("docker is not available in test environment")

    info_result = subprocess.run(
        ["docker", "info"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if info_result.returncode != 0:
        pytest.skip("docker daemon is not running in test environment")

    config_result = subprocess.run(
        ["docker", "compose", "config"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert config_result.returncode == 0, config_result.stderr

    build_result = subprocess.run(
        ["docker", "build", "-f", "Dockerfile", "."],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert build_result.returncode == 0, build_result.stderr


@pytest.mark.integration
def test_docker_compose_boots_and_healthz_if_available():
    if shutil.which("docker") is None:
        pytest.skip("docker is not available in test environment")

    info_result = subprocess.run(
        ["docker", "info"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if info_result.returncode != 0:
        pytest.skip("docker daemon is not running in test environment")

    up_result = subprocess.run(
        ["docker", "compose", "up", "--build", "-d"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        assert up_result.returncode == 0, up_result.stderr
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:5000/healthz", timeout=3
                ) as resp:
                    body = resp.read().decode("utf-8")
                    assert resp.status == 200
                    assert "ok" in body
                    return
            except (urllib.error.URLError, TimeoutError):
                time.sleep(3)
        raise AssertionError("healthz did not become ready in time")
    finally:
        subprocess.run(
            ["docker", "compose", "down", "-v"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
