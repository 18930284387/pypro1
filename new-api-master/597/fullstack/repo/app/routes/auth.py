from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from ..security import get_client_ip
from ..services.auth_service import authenticate

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.get("/login")
def login():
    return render_template("auth/login.html")


@auth_bp.post("/login")
def do_login():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    user, error = authenticate(username, password, ip=get_client_ip() or "-")
    if error:
        flash("Invalid username or password.", "error")
        return render_template("auth/login.html"), 400

    session["user_id"] = user.id
    session["last_seen"] = ""
    return redirect(url_for("dashboard.index"))


@auth_bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
