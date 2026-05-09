import os
import re
from http.cookiejar import CookieJar
from urllib import parse, request

import pytest

pytestmark = pytest.mark.e2e


def _must_get_env(name):
    value = (os.getenv(name) or "").strip()
    if not value:
        pytest.skip(f"{name} is not set")
    return value


def test_e2e_login_and_healthz():
    base_url = (os.getenv("E2E_BASE_URL") or "http://127.0.0.1:5000").rstrip("/")
    username = _must_get_env("E2E_USERNAME")
    password = _must_get_env("E2E_PASSWORD")

    opener = request.build_opener(request.HTTPCookieProcessor(CookieJar()))

    login_page = opener.open(f"{base_url}/auth/login", timeout=5)
    html = login_page.read().decode("utf-8")
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None

    data = parse.urlencode(
        {
            "csrf_token": match.group(1),
            "username": username,
            "password": password,
        }
    ).encode("utf-8")
    login_resp = opener.open(f"{base_url}/auth/login", data=data, timeout=5)
    assert login_resp.geturl().rstrip("/") == f"{base_url}"

    index_resp = opener.open(f"{base_url}/", timeout=5)
    assert index_resp.status == 200

    health_resp = opener.open(f"{base_url}/healthz", timeout=5)
    assert health_resp.status == 200
    assert b'"status":"ok"' in health_resp.read().replace(b" ", b"")
