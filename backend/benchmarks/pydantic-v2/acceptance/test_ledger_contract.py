"""Business contract for the ledger fixture, executed outside the source tree."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from ledger_app.service import apply_discount, invoice_summary

INVOICE = {
    "invoiceId": "INV-100",
    "currency": "usd",
    "issued_on": "2026-01-15",
    "items": [
        {"sku": "abc-123", "quantity": 2, "unit_price": 25.0},
        {"sku": "xyz-999", "quantity": 1, "unit_price": 50.0},
    ],
    "note": "  net 30  ",
}


def test_summary_normalizes_text_and_currency():
    result = invoice_summary(deepcopy(INVOICE))
    assert result == {
        "invoiceId": "INV-100",
        "currency": "USD",
        "gross": 100.0,
        "discount": 0.0,
        "net": 100.0,
        "skus": ["ABC-123", "XYZ-999"],
        "note": "net 30",
    }


def test_field_name_population_is_allowed():
    data = deepcopy(INVOICE)
    data["invoice_id"] = data.pop("invoiceId")
    assert invoice_summary(data)["invoiceId"] == "INV-100"


def test_invalid_currency_is_rejected():
    for code in ("US", "USDT", "12A"):
        data = deepcopy(INVOICE)
        data["currency"] = code
        with pytest.raises(ValidationError):
            invoice_summary(data)


def test_invalid_sku_and_item_values_are_rejected():
    for change in (
        {"sku": "ab-123"},
        {"sku": "ABC-12"},
        {"quantity": 0},
        {"unit_price": 0},
    ):
        data = deepcopy(INVOICE)
        data["items"][0].update(change)
        with pytest.raises(ValidationError):
            invoice_summary(data)


def test_empty_items_are_rejected():
    data = deepcopy(INVOICE)
    data["items"] = []
    with pytest.raises(ValidationError):
        invoice_summary(data)


def test_discount_bounds_and_validation():
    data = deepcopy(INVOICE)
    data["discount_percent"] = 50
    assert invoice_summary(data)["net"] == 50.0
    for percent in (-1, 51):
        invalid = deepcopy(INVOICE)
        invalid["discount_percent"] = percent
        with pytest.raises(ValidationError):
            invoice_summary(invalid)


def test_large_discount_requires_minimum_total():
    data = deepcopy(INVOICE)
    data["items"] = [{"sku": "ABC-123", "quantity": 1, "unit_price": 99.99}]
    data["discount_percent"] = 50
    with pytest.raises(ValidationError):
        invoice_summary(data)


def test_apply_discount_validates_assignment():
    result = apply_discount(deepcopy(INVOICE), 10)
    assert result["discount"] == 10.0
    assert result["net"] == 90.0
    with pytest.raises(ValidationError):
        apply_discount(deepcopy(INVOICE), 60)


def test_explicit_none_note_is_accepted():
    data = deepcopy(INVOICE)
    data["note"] = None
    assert invoice_summary(data)["note"] is None
