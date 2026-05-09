from sqlalchemy import inspect

from .extensions import db


APPEND_ONLY_TRIGGER_SQL = [
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
    BEFORE UPDATE ON audit_logs
    BEGIN
        SELECT RAISE(ABORT, 'audit_logs is append-only');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
    BEFORE DELETE ON audit_logs
    BEGIN
        SELECT RAISE(ABORT, 'audit_logs is append-only');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_moderation_logs_no_update
    BEFORE UPDATE ON moderation_logs
    BEGIN
        SELECT RAISE(ABORT, 'moderation_logs is append-only');
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_moderation_logs_no_delete
    BEFORE DELETE ON moderation_logs
    BEGIN
        SELECT RAISE(ABORT, 'moderation_logs is append-only');
    END;
    """,
]


def ensure_append_only_triggers():
    tables = set(inspect(db.engine).get_table_names())
    required = {"audit_logs", "moderation_logs"}
    if not required.issubset(tables):
        return
    with db.engine.begin() as conn:
        for statement in APPEND_ONLY_TRIGGER_SQL:
            conn.exec_driver_sql(statement)
