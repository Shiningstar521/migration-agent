"""Core public behavior of the fixed historical pagination repository."""

import pytest
from fastapi_pagination import Page, Params, paginate
from fastapi_pagination.default import OptionalParams
from pydantic import BaseModel, ValidationError


class Item(BaseModel):
    name: str


def test_default_params():
    params = Params()
    assert (params.page, params.size) == (1, 50)
    assert params.to_raw_params().offset == 0


@pytest.mark.parametrize("data", [{"page": 0}, {"size": 0}, {"size": 101}])
def test_invalid_params(data):
    with pytest.raises(ValidationError):
        Params(**data)


def test_page_count_and_items():
    result = paginate([1, 2, 3, 4, 5], Params(page=2, size=2))
    assert (result.items, result.total, result.page, result.size, result.pages) == (
        [3, 4],
        5,
        2,
        2,
        3,
    )


def test_generic_page_preserves_item_model():
    page = Page[Item].create([Item(name="Ada")], Params(), total=1)
    assert isinstance(page.items[0], Item)
    assert page.items[0].name == "Ada"


def test_optional_pagination():
    raw = OptionalParams().to_raw_params()
    assert raw.limit is None
    assert raw.offset is None


def test_custom_parameter_defaults():
    page_type = Page[int].with_custom_options(size=2)
    params = page_type.__params_type__()
    assert params.size == 2
    assert params.to_raw_params().limit == 2
