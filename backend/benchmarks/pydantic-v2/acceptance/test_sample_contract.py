"""Business contract executed outside the editable source tree."""

import pytest
from pydantic import ValidationError
from sample_app.service import customer_payload, purchase_total


@pytest.mark.parametrize("field", ["customerName", "customer_name"])
def test_missing_optional_field_keeps_default(field):
    assert customer_payload({field: "Ada"}) == {"customerName": "Ada", "nickname": None, "tags": []}


def test_explicit_null_is_accepted():
    assert customer_payload({"customerName": "Ada", "nickname": None})["nickname"] is None


def test_values_and_per_item_normalization():
    result = customer_payload({"customerName": "Ada", "nickname": "A", "tags": [" VIP ", "New"]})
    assert result == {"customerName": "Ada", "nickname": "A", "tags": ["vip", "new"]}


@pytest.mark.parametrize("tags", [[""], ["ok", "   "]])
def test_invalid_list_item_is_rejected(tags):
    with pytest.raises(ValidationError):
        customer_payload({"customerName": "Ada", "nickname": None, "tags": tags})


def test_field_required_and_integer_coercion():
    assert purchase_total({"quantity": "2", "unit_price": 12.5}) == 25.0
    with pytest.raises(ValidationError):
        purchase_total({"unit_price": 12.5})


@pytest.mark.parametrize("price", [0, -1])
def test_invalid_price_is_rejected(price):
    with pytest.raises(ValidationError):
        purchase_total({"quantity": 1, "unit_price": price})


def test_mutable_defaults_are_not_shared():
    first = customer_payload({"customerName": "Ada", "nickname": None})
    first["tags"].append("changed")
    assert customer_payload({"customerName": "Grace", "nickname": None})["tags"] == []
