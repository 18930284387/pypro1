from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from .permissions import has_permission


def login_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapper


def permission_required(permission):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            if not has_permission(getattr(g, "current_user", None), permission):
                abort(403)
            return view_func(*args, **kwargs)

        return wrapper

    return decorator
