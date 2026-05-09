ROLE_PERMISSIONS = {
    "Admin": {
        "users.manage",
        "users.force_reset_password",
        "trainees.view_all",
        "trainees.edit",
        "finance.view",
        "finance.create",
        "finance.edit",
        "finance.void",
        "finance.close_month",
        "finance.import",
        "reviews.moderate",
        "reviews.create",
        "reviews.engage",
        "reviews.view_all",
        "dashboard.view",
        "audit.view",
        "notifications.manage",
        "tasks.view",
        "tasks.manage",
        "tasks.update",
        "exports.access",
        "exports.schedule.manage",
        "exports.transactions.download",
        "exports.reviews.download",
    },
    "Staff": {
        "trainees.view_all",
        "trainees.edit",
        "finance.view",
        "finance.create",
        "finance.edit",
        "finance.import",
        "reviews.view_all",
        "reviews.create",
        "reviews.engage",
        "dashboard.view",
        "tasks.view",
        "tasks.update",
        "exports.access",
        "exports.schedule.manage",
        "exports.transactions.download",
        "exports.reviews.download",
    },
    "Instructor": {
        "trainees.view_self",
        "trainees.note.create",
        "reviews.create",
        "reviews.engage",
        "dashboard.view",
        "tasks.view",
        "tasks.update",
    },
    "Auditor": {
        "finance.view",
        "reviews.view_all",
        "reviews.moderate",
        "reviews.engage",
        "dashboard.view",
        "audit.view",
        "tasks.view",
        "exports.access",
        "exports.schedule.manage",
        "exports.transactions.download",
        "exports.reviews.download",
    },
    "Customer": {
        "reviews.create",
    },
}


ALLOWED_ROLES = tuple(ROLE_PERMISSIONS.keys())


def is_valid_role(role):
    return role in ROLE_PERMISSIONS


def has_permission(user, permission):
    if not user or not getattr(user, "is_active", False):
        return False
    return permission in ROLE_PERMISSIONS.get(user.role, set())
