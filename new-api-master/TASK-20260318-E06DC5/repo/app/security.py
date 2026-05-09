from datetime import datetime, timedelta
import ipaddress

from flask import (
    current_app,
    g,
    has_request_context,
    redirect,
    request,
    session,
    url_for,
)

from .extensions import db
from .models import User
from .permissions import has_permission


def init_security_hooks(app):
    @app.before_request
    def load_user_and_check_timeout():
        g.current_user = None
        g.current_site_id = None
        user_id = session.get("user_id")
        if not user_id:
            return None

        user = db.session.get(User, user_id)
        if not user or not user.is_active:
            session.clear()
            return redirect(url_for("auth.login"))

        if user.is_blacklisted:
            session.clear()
            return "Forbidden", 403

        if not getattr(user, "site_id", None):
            session.clear()
            return "Forbidden", 403

        last_seen_raw = session.get("last_seen")
        if last_seen_raw:
            last_seen = datetime.fromisoformat(last_seen_raw)
            if datetime.utcnow() - last_seen > timedelta(
                minutes=app.config["PERMANENT_SESSION_LIFETIME_MINUTES"]
            ):
                session.clear()
                return redirect(url_for("auth.login"))

        session["last_seen"] = datetime.utcnow().isoformat()
        g.current_user = user
        g.current_site_id = user.site_id

    @app.context_processor
    def inject_acl_helpers():
        return {
            "current_user": getattr(g, "current_user", None),
            "has_permission": lambda p: has_permission(
                getattr(g, "current_user", None), p
            ),
        }


def get_client_ip():
    if not has_request_context():
        return None

    remote_addr = (request.remote_addr or "").strip()
    if not remote_addr:
        return None

    if not current_app.config.get("TRUST_PROXY_HEADERS", False):
        return remote_addr

    remote_ip = _parse_ip(remote_addr)
    if remote_ip is None:
        return remote_addr

    trusted_proxy_networks = _trusted_proxy_networks()
    if not trusted_proxy_networks or not any(
        remote_ip in network for network in trusted_proxy_networks
    ):
        return remote_addr

    header_name = current_app.config.get("TRUSTED_CLIENT_IP_HEADER", "X-Forwarded-For")
    forwarded_raw = (request.headers.get(header_name) or "").strip()
    if not forwarded_raw:
        return remote_addr

    forwarded_hops = [hop.strip() for hop in forwarded_raw.split(",") if hop.strip()]
    if len(forwarded_hops) != 1:
        return remote_addr

    forwarded_ip = _parse_ip(forwarded_hops[0])
    if forwarded_ip is None:
        return remote_addr
    return str(forwarded_ip)


def _parse_ip(value):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def _trusted_proxy_networks():
    cidrs = current_app.config.get("TRUSTED_PROXY_CIDRS", [])
    networks = []
    for cidr in cidrs:
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            current_app.logger.warning("Invalid trusted proxy CIDR ignored: %s", cidr)
    return networks
