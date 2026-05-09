import csv
import hashlib
import io
import json
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from difflib import SequenceMatcher

from flask import current_app
from openpyxl import load_workbook

from ..extensions import db
from ..models import (
    DuplicateDecision,
    ImportBatch,
    ImportRowError,
    ImportRowStaging,
    Location,
    MonthlyClosure,
    Transaction,
    TransactionVersion,
    User,
)
from .audit_service import log_action


class FinanceImportValidationError(ValueError):
    pass


class InvalidMergeTargetError(FinanceImportValidationError):
    pass


AMOUNT_QUANT = Decimal("0.01")


def make_fingerprint(payload):
    amount = _normalize_amount(payload.get("amount", 0))
    base = "|".join(
        [
            str(payload.get("payer_payee", "")).strip().lower(),
            f"{amount:.2f}",
            str(payload.get("tx_date", "")),
            str(payload.get("location_id", "")),
            str(payload.get("payment_method", "")).strip().lower(),
        ]
    )
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def is_month_closed(tx_date, location_id):
    return (
        MonthlyClosure.query.filter_by(
            year=tx_date.year,
            month=tx_date.month,
            location_id=location_id,
        ).first()
        is not None
    )


def _ensure_month_open(tx_date, location_id, error_message):
    if is_month_closed(tx_date, int(location_id)):
        raise ValueError(error_message)


def create_transaction(actor, data, commit=True):
    _validate_tx_type(data["tx_type"])
    location_id = int(data["location_id"])
    handler_id = int(data["handler_id"])
    amount = _normalize_amount(data["amount"])
    tx_date = data["tx_date"]

    _validate_transaction_refs(location_id, handler_id, actor.site_id)
    _ensure_month_open(tx_date, location_id, "Month already closed for location")

    tx = Transaction(
        tx_type=data["tx_type"],
        payer_payee=data["payer_payee"],
        amount=amount,
        tx_date=tx_date,
        location_id=location_id,
        handler_id=handler_id,
        payment_method=data["payment_method"],
        category=data["category"],
        description=data.get("description"),
        site_id=actor.site_id,
        fingerprint=make_fingerprint(data),
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.session.add(tx)
    db.session.flush()

    db.session.add(
        TransactionVersion(
            transaction_id=tx.id,
            site_id=actor.site_id,
            version=1,
            snapshot_json=json.dumps(_snapshot(tx), ensure_ascii=True),
            change_reason="create",
            changed_by_id=actor.id,
        )
    )
    log_action(actor.id, "finance.create", "finance", f"tx={tx.id}")
    if commit:
        db.session.commit()
    return tx


def update_transaction(actor, tx, data, reason, commit=True):
    _ensure_same_site(actor, tx)
    source_tx_date = tx.tx_date
    source_location_id = tx.location_id
    target_tx_date = data.get("tx_date", tx.tx_date)
    target_location_id = int(data.get("location_id", tx.location_id))
    target_handler_id = int(data.get("handler_id", tx.handler_id))

    _validate_transaction_refs(target_location_id, target_handler_id, actor.site_id)

    _ensure_month_open(
        source_tx_date, source_location_id, "Closed month cannot be edited"
    )
    _ensure_month_open(
        target_tx_date,
        target_location_id,
        "Target month already closed for location",
    )

    normalized = dict(data)
    if "tx_type" in normalized:
        _validate_tx_type(normalized["tx_type"])
    if "amount" in normalized:
        normalized["amount"] = _normalize_amount(normalized["amount"])
    if "location_id" in normalized:
        normalized["location_id"] = int(normalized["location_id"])
    if "handler_id" in normalized:
        normalized["handler_id"] = int(normalized["handler_id"])

    for key in [
        "tx_type",
        "payer_payee",
        "amount",
        "tx_date",
        "location_id",
        "handler_id",
        "payment_method",
        "category",
        "description",
    ]:
        if key in normalized:
            setattr(tx, key, normalized[key])

    tx.version += 1
    tx.updated_by_id = actor.id
    tx.fingerprint = make_fingerprint(
        {
            "payer_payee": tx.payer_payee,
            "amount": tx.amount,
            "tx_date": tx.tx_date,
            "location_id": tx.location_id,
            "payment_method": tx.payment_method,
        }
    )

    db.session.add(
        TransactionVersion(
            transaction_id=tx.id,
            site_id=actor.site_id,
            version=tx.version,
            snapshot_json=json.dumps(_snapshot(tx), ensure_ascii=True),
            change_reason=reason,
            changed_by_id=actor.id,
        )
    )
    log_action(actor.id, "finance.edit", "finance", f"tx={tx.id}; reason={reason}")
    if commit:
        db.session.commit()
    return tx


def void_transaction(actor, tx, reason):
    _ensure_same_site(actor, tx)
    reason = _normalize_reason(reason)
    if is_month_closed(tx.tx_date, tx.location_id):
        raise ValueError("Closed month cannot be voided")
    if tx.status == "void":
        return tx

    tx.status = "void"
    tx.void_reason = reason
    tx.version += 1
    tx.updated_by_id = actor.id
    db.session.add(
        TransactionVersion(
            transaction_id=tx.id,
            site_id=actor.site_id,
            version=tx.version,
            snapshot_json=json.dumps(_snapshot(tx), ensure_ascii=True),
            change_reason=f"void:{reason}",
            changed_by_id=actor.id,
        )
    )
    log_action(actor.id, "finance.void", "finance", f"tx={tx.id}; reason={reason}")
    db.session.commit()
    return tx


def reverse_transaction(actor, tx, reason):
    _ensure_same_site(actor, tx)
    reason = _normalize_reason(reason)
    if tx.status != "active":
        raise ValueError("Only active transactions can be reversed")
    _ensure_month_open(tx.tx_date, tx.location_id, "Closed month cannot be reversed")
    reverse_date = date.today()
    _ensure_month_open(
        reverse_date,
        tx.location_id,
        "Target month already closed for location",
    )

    reverse = Transaction(
        tx_type="expense" if tx.tx_type == "income" else "income",
        payer_payee=f"REVERSE:{tx.payer_payee}",
        amount=tx.amount,
        tx_date=reverse_date,
        location_id=tx.location_id,
        handler_id=tx.handler_id,
        payment_method=tx.payment_method,
        category=f"reverse:{tx.category}",
        description=reason,
        site_id=actor.site_id,
        status="reversed",
        void_reason=reason,
        fingerprint=make_fingerprint(
            {
                "payer_payee": f"REVERSE:{tx.payer_payee}",
                "amount": tx.amount,
                "tx_date": reverse_date,
                "location_id": tx.location_id,
                "payment_method": tx.payment_method,
            }
        ),
        created_by_id=actor.id,
        updated_by_id=actor.id,
        reverse_of_tx_id=tx.id,
    )
    tx.status = "reversed"
    tx.void_reason = reason
    tx.version += 1
    tx.updated_by_id = actor.id
    db.session.add(reverse)
    db.session.add(
        TransactionVersion(
            transaction_id=tx.id,
            site_id=actor.site_id,
            version=tx.version,
            snapshot_json=json.dumps(_snapshot(tx), ensure_ascii=True),
            change_reason=f"reverse:{reason}",
            changed_by_id=actor.id,
        )
    )
    log_action(
        actor.id,
        "finance.reverse",
        "finance",
        f"source={tx.id}; reverse={reverse.id}; reason={reason}",
    )
    db.session.commit()
    return reverse


def close_month(actor, year, month, location_id):
    _validate_close_period(year, month)
    location = db.session.get(Location, location_id)
    if not location or location.site_id != actor.site_id:
        raise ValueError("location not found")

    exists = MonthlyClosure.query.filter_by(
        year=year, month=month, location_id=location_id
    ).first()
    if exists:
        return exists
    closure = MonthlyClosure(
        year=year,
        month=month,
        site_id=actor.site_id,
        location_id=location_id,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.session.add(closure)
    log_action(
        actor.id, "finance.close_month", "finance", f"{year}-{month} loc={location_id}"
    )
    db.session.commit()
    return closure


def duplicate_candidates(payload, site_id=None):
    exact_query = Transaction.query.filter_by(fingerprint=make_fingerprint(payload))
    if site_id is not None:
        exact_query = exact_query.filter_by(site_id=site_id)
    exact = exact_query.all()
    candidates = []
    threshold = current_app.config["DEDUPE_SIMILARITY_THRESHOLD"]
    target = "|".join(
        [
            payload.get("payer_payee", "").lower(),
            f"{_normalize_amount(payload.get('amount', 0)):.2f}",
            str(payload.get("tx_date")),
            str(payload.get("location_id")),
            payload.get("payment_method", "").lower(),
        ]
    )

    candidate_query = Transaction.query
    if site_id is not None:
        candidate_query = candidate_query.filter_by(site_id=site_id)
    for tx in candidate_query.order_by(Transaction.id.desc()).limit(300).all():
        src = "|".join(
            [
                tx.payer_payee.lower(),
                f"{_normalize_amount(tx.amount):.2f}",
                str(tx.tx_date),
                str(tx.location_id),
                tx.payment_method.lower(),
            ]
        )
        score = SequenceMatcher(None, target, src).ratio()
        if score >= threshold:
            candidates.append((tx, score))

    return exact, sorted(candidates, key=lambda x: x[1], reverse=True)


def preview_import(actor, filename, content_bytes):
    rows = _read_rows(filename, content_bytes)
    batch = ImportBatch(
        source_file=filename,
        site_id=actor.site_id,
        total_rows=len(rows),
        valid_rows=0,
        rejected_rows=0,
        status="preview",
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.session.add(batch)
    db.session.flush()

    for idx, row in enumerate(rows, start=2):
        normalized, err = _normalize_import_row(row)
        if err:
            batch.rejected_rows += 1
            db.session.add(
                ImportRowError(
                    site_id=actor.site_id,
                    batch_id=batch.id,
                    row_number=idx,
                    error_message=err,
                )
            )
        else:
            batch.valid_rows += 1
            db.session.add(
                ImportRowStaging(
                    site_id=actor.site_id,
                    batch_id=batch.id,
                    row_number=idx,
                    payload_json=json.dumps(
                        normalized,
                        ensure_ascii=True,
                        default=_json_default_serializer,
                    ),
                )
            )

    log_action(actor.id, "finance.import.preview", "import", f"batch={batch.id}")
    db.session.commit()
    return batch


def confirm_import_batch(
    actor, batch_id, duplicate_decision="keep", merge_target_tx_id=None
):
    try:
        batch = db.session.get(ImportBatch, batch_id)
        if not batch or batch.site_id != actor.site_id:
            raise ValueError("batch not found")
        if batch.status == "confirmed":
            raise ValueError("batch already confirmed")
        if duplicate_decision not in {"keep", "merge"}:
            raise FinanceImportValidationError(
                "duplicate_decision must be keep or merge"
            )
        if duplicate_decision == "merge":
            if merge_target_tx_id in (None, ""):
                raise InvalidMergeTargetError(
                    "merge_target_tx_id is required for merge decision"
                )
            try:
                merge_target_tx_id = int(merge_target_tx_id)
            except (TypeError, ValueError) as exc:
                raise InvalidMergeTargetError("invalid merge_target_tx_id") from exc
            if merge_target_tx_id <= 0:
                raise InvalidMergeTargetError("invalid merge_target_tx_id")
            merge_target = db.session.get(Transaction, merge_target_tx_id)
            if not merge_target:
                raise InvalidMergeTargetError("merge_target_tx_id not found")
            if merge_target.site_id != actor.site_id:
                raise InvalidMergeTargetError("merge_target_tx_id cross-site forbidden")

        staged = (
            ImportRowStaging.query.filter_by(batch_id=batch.id)
            .order_by(ImportRowStaging.row_number.asc())
            .all()
        )
        imported = 0
        duplicate = 0

        for row in staged:
            payload = _restore_staged_payload(json.loads(row.payload_json))
            dup = Transaction.query.filter_by(
                site_id=actor.site_id, fingerprint=make_fingerprint(payload)
            ).first()
            if dup:
                duplicate += 1
                target_id = (
                    merge_target_tx_id if duplicate_decision == "merge" else dup.id
                )
                db.session.add(
                    DuplicateDecision(
                        site_id=actor.site_id,
                        context="import",
                        decision=duplicate_decision,
                        operator_id=actor.id,
                        target_tx_id=target_id,
                        batch_id=batch.id,
                        row_number=row.row_number,
                    )
                )
                db.session.add(
                    ImportRowError(
                        site_id=actor.site_id,
                        batch_id=batch.id,
                        row_number=row.row_number,
                        error_message=(
                            "duplicate matched existing transaction "
                            f"(decision={duplicate_decision}, target={target_id})"
                        ),
                    )
                )
                continue

            try:
                with db.session.begin_nested():
                    create_transaction(actor, payload, commit=False)
                imported += 1
            except Exception as exc:
                db.session.add(
                    ImportRowError(
                        site_id=actor.site_id,
                        batch_id=batch.id,
                        row_number=row.row_number,
                        error_message=f"import failed: {exc}",
                    )
                )

        batch.status = "confirmed"
        batch.updated_by_id = actor.id
        log_action(
            actor.id,
            "finance.import.confirm",
            "import",
            f"batch={batch.id}; imported={imported}; duplicate={duplicate}",
        )
        db.session.commit()
        return {"batch": batch, "imported": imported, "duplicate": duplicate}
    except Exception:
        db.session.rollback()
        raise


def _snapshot(tx):
    return {
        "tx_type": tx.tx_type,
        "payer_payee": tx.payer_payee,
        "amount": f"{_normalize_amount(tx.amount):.2f}",
        "tx_date": tx.tx_date.isoformat()
        if isinstance(tx.tx_date, date)
        else str(tx.tx_date),
        "location_id": tx.location_id,
        "handler_id": tx.handler_id,
        "payment_method": tx.payment_method,
        "category": tx.category,
        "description": tx.description,
        "status": tx.status,
        "void_reason": tx.void_reason,
    }


def _validate_transaction_refs(location_id, handler_id, site_id):
    location = db.session.get(Location, location_id)
    if not location or location.site_id != site_id:
        raise ValueError("location not found")

    handler = db.session.get(User, handler_id)
    if (
        not handler
        or handler.site_id != site_id
        or not handler.is_active
        or handler.role not in {"Admin", "Staff"}
    ):
        raise ValueError("handler not found")


def _validate_tx_type(tx_type):
    if tx_type not in {"income", "expense"}:
        raise ValueError("tx_type must be income or expense")


def _normalize_amount(value):
    try:
        amount = Decimal(str(value)).quantize(AMOUNT_QUANT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("amount must be a valid decimal") from exc
    if amount <= 0:
        raise ValueError("amount must be greater than 0")
    return amount


def _validate_close_period(year, month):
    if month < 1 or month > 12:
        raise ValueError("month must be between 1 and 12")
    if year < 2000 or year > 2100:
        raise ValueError("year must be between 2000 and 2100")


def _normalize_reason(reason):
    value = (reason or "").strip()
    if not value:
        raise ValueError("Reason is required")
    return value


def _ensure_same_site(actor, tx):
    if getattr(actor, "site_id", None) != getattr(tx, "site_id", None):
        raise ValueError("Cross-site transaction access denied")


def resolve_merge_target(actor, merge_target_tx_id):
    try:
        target_id = int(merge_target_tx_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("merge target transaction id is invalid") from exc
    if target_id <= 0:
        raise ValueError("merge target transaction id is invalid")
    merge_target = db.session.get(Transaction, target_id)
    if not merge_target:
        raise ValueError("merge target transaction not found")
    _ensure_same_site(actor, merge_target)
    return merge_target


def _read_rows(filename, content_bytes):
    if filename.lower().endswith(".csv"):
        text = content_bytes.decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(text)))
    if filename.lower().endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(content_bytes), read_only=True)
        ws = wb.active
        headers = []
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                headers = [str(v).strip() for v in row]
                continue
            rows.append({headers[j]: row[j] for j in range(len(headers))})
        return rows
    raise ValueError("Only CSV/XLSX import is supported")


def _validate_import_row(row):
    required = [
        "tx_type",
        "payer_payee",
        "amount",
        "tx_date",
        "location_id",
        "handler_id",
        "payment_method",
        "category",
    ]
    for field in required:
        if field not in row or row[field] in (None, ""):
            return f"missing {field}"
    try:
        _normalize_amount(row["amount"])
    except ValueError:
        return "invalid amount"
    return None


def _normalize_import_row(row):
    err = _validate_import_row(row)
    if err:
        return None, err

    tx_date = row["tx_date"]
    try:
        if hasattr(tx_date, "date"):
            tx_date = tx_date.date()
        elif isinstance(tx_date, date):
            pass
        else:
            tx_date = date.fromisoformat(str(tx_date).strip())

        normalized = {
            "tx_type": str(row["tx_type"]).strip().lower(),
            "payer_payee": str(row["payer_payee"]).strip(),
            "amount": _normalize_amount(row["amount"]),
            "tx_date": tx_date,
            "location_id": int(row["location_id"]),
            "handler_id": int(row["handler_id"]),
            "payment_method": str(row["payment_method"]).strip(),
            "category": str(row["category"]).strip(),
            "description": str(row.get("description", "") or "").strip(),
        }
    except (TypeError, ValueError):
        return None, "invalid row values"

    if normalized["tx_type"] not in {"income", "expense"}:
        return None, "tx_type must be income or expense"
    return normalized, None


def _json_default_serializer(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _restore_staged_payload(payload):
    restored = dict(payload)
    tx_date_value = restored.get("tx_date")
    if isinstance(tx_date_value, str):
        restored["tx_date"] = date.fromisoformat(tx_date_value)
    if "amount" in restored:
        restored["amount"] = _normalize_amount(restored["amount"])
    return restored
