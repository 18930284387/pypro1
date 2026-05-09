from flask import g


def user_site_id(user=None):
    resolved = user or getattr(g, "current_user", None)
    return getattr(resolved, "site_id", None)


def apply_site_scope(query, model, user=None):
    site_id = user_site_id(user)
    if site_id is None:
        return query.filter(model.id == -1)
    if hasattr(model, "site_id"):
        return query.filter(model.site_id == site_id)
    return query


def same_site(record, user=None):
    site_id = user_site_id(user)
    if record is None or site_id is None:
        return False
    if hasattr(record, "site_id"):
        return record.site_id == site_id
    return False
