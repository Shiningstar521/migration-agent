"""Business contract for the catalog fixture, executed outside the source tree."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from catalog_app.service import (
    envelope_payload,
    load_row,
    product_fields,
    product_payload,
)

PRODUCT = {
    "productId": "SKU-1",
    "name": "Travel Mug",
    "price": 12.5,
    "tags": [" Kitchen ", "Sale"],
    "category": {
        "name": "  Drinkware  ",
        "children": [{"name": "Mugs", "children": []}],
    },
}


def test_product_fields_are_reported_in_definition_order():
    assert product_fields() == ["product_id", "name", "price", "tags", "category"]


def test_product_payload_normalizes_aliases_and_tags():
    result = product_payload(deepcopy(PRODUCT))
    assert result["productId"] == "SKU-1"
    assert result["tags"] == ["kitchen", "sale"]
    assert result["category"]["name"] == "Drinkware"
    assert result["category"]["children"][0]["name"] == "Mugs"


def test_none_tags_become_an_empty_list():
    data = deepcopy(PRODUCT)
    data["tags"] = None
    assert product_payload(data)["tags"] == []


def test_blank_or_invalid_product_values_are_rejected():
    for change in ({"tags": ["ok", "   "]}, {"price": 0}, {"name": ""}):
        data = deepcopy(PRODUCT)
        data.update(change)
        with pytest.raises(ValidationError):
            product_payload(data)


def test_recursive_category_rejects_blank_name():
    data = deepcopy(PRODUCT)
    data["category"]["children"][0]["name"] = "   "
    with pytest.raises(ValidationError):
        product_payload(data)


def test_mutable_defaults_are_not_shared():
    first = product_payload({"productId": "SKU-2", "name": "Pen", "price": 1.5})
    first["tags"].append("changed")
    first["category"] = {"name": "Writing", "children": []}
    second = product_payload({"productId": "SKU-3", "name": "Pencil", "price": 1.0})
    assert second["tags"] == []
    assert second["category"] is None


def test_load_row_reads_attributes():
    row = SimpleNamespace(
        product_id="SKU-4",
        name="Lamp",
        price=20.0,
        tags=[" Home "],
        category=None,
    )
    result = load_row(row)
    assert result["productId"] == "SKU-4"
    assert result["tags"] == ["home"]


def test_envelope_wraps_typed_product():
    result = envelope_payload(deepcopy(PRODUCT), {"source": "catalog"})
    assert result["data"]["productId"] == "SKU-1"
    assert result["data"]["tags"] == ["kitchen", "sale"]
    assert result["meta"] == {"source": "catalog"}
    assert envelope_payload(deepcopy(PRODUCT))["meta"] == {}
