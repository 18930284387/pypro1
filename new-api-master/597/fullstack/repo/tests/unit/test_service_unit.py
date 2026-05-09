from datetime import date

import pytest

from app.extensions import db
from app.models import Location, Site, Transaction, User
from app.routes.reviews import _is_valid_public_submit_token
from app.services.finance_service import (
    _normalize_amount,
    _normalize_reason,
    resolve_merge_target,
)
from app.services.review_service import validate_score_value


def test_validate_score_value_accepts_integer_in_range():
    assert validate_score_value("5", "overall_score") == 5


@pytest.mark.parametrize("bad_value", ["", "abc", None])
def test_validate_score_value_rejects_non_numeric(bad_value):
    with pytest.raises(ValueError):
        validate_score_value(bad_value, "professionalism")


@pytest.mark.parametrize("bad_value", [0, 6, -1, 10])
def test_validate_score_value_rejects_out_of_range(bad_value):
    with pytest.raises(ValueError):
        validate_score_value(bad_value, "punctuality")


def test_normalize_reason_rejects_blank_text():
    with pytest.raises(ValueError):
        _normalize_reason("   ")


def test_normalize_reason_returns_trimmed_text():
    assert _normalize_reason("  valid reason  ") == "valid reason"


def test_normalize_amount_accepts_positive_decimal():
    assert str(_normalize_amount("10.235")) == "10.24"


@pytest.mark.parametrize("value", ["0", "-1", "abc", None])
def test_normalize_amount_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        _normalize_amount(value)


def test_public_token_validation_requires_site_token_by_default(app):
    with app.app_context():
        app.config["PUBLIC_REVIEW_SITE_TOKENS"] = {"1": "site-token-a"}
        app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "global-token"
        app.config["ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN"] = False

        assert _is_valid_public_submit_token(1, "site-token-a") is True
        assert _is_valid_public_submit_token(1, "global-token") is False
        assert _is_valid_public_submit_token(2, "global-token") is False


def test_public_token_validation_allows_explicit_global_override(app):
    with app.app_context():
        app.config["PUBLIC_REVIEW_SITE_TOKENS"] = {}
        app.config["PUBLIC_REVIEW_SUBMIT_TOKEN"] = "global-token"
        app.config["ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN"] = True

        assert _is_valid_public_submit_token(2, "global-token") is True


def test_resolve_merge_target_rejects_cross_site(app):
    with app.app_context():
        if not db.session.get(Site, 2):
            db.session.add(Site(id=2, name="Unit Site B"))
            db.session.flush()

        actor = User(
            site_id=1,
            username="unit_actor",
            full_name="Unit Actor",
            role="Admin",
            is_active=True,
        )
        actor.set_password("StrongPass@12345")
        owner = User(
            site_id=2,
            username="unit_owner",
            full_name="Unit Owner",
            role="Admin",
            is_active=True,
        )
        owner.set_password("StrongPass@12345")
        db.session.add_all([actor, owner])
        db.session.flush()

        loc = Location(name="Unit Merge Target", site_id=2)
        db.session.add(loc)
        db.session.flush()

        target = Transaction(
            site_id=2,
            tx_type="income",
            payer_payee="Target",
            amount=100,
            tx_date=date(2026, 4, 13),
            location_id=loc.id,
            handler_id=owner.id,
            payment_method="cash",
            category="tuition",
            status="active",
            fingerprint="unit-fingerprint",
            version=1,
            created_by_id=owner.id,
            updated_by_id=owner.id,
        )
        db.session.add(target)
        db.session.commit()

        with pytest.raises(ValueError):
            resolve_merge_target(actor, target.id)
