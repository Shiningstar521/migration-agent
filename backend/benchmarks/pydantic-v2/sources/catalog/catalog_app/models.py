from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, Field, validator
from pydantic.generics import GenericModel

T = TypeVar("T")


class Category(BaseModel):
    name: str
    children: list["Category"] = []

    @validator("name")
    def normalize_name(cls, value):
        name = value.strip()
        if not name:
            raise ValueError("name must not be blank")
        return name


Category.update_forward_refs()


class Product(BaseModel):
    product_id: str = Field(..., alias="productId")
    name: str = Field(..., min_length=1)
    price: float = Field(..., gt=0)
    tags: list[str] = []
    category: Optional[Category] = None

    class Config:
        orm_mode = True
        allow_population_by_field_name = True

    @validator("tags", pre=True)
    def ensure_tags(cls, value):
        if value is None:
            return []
        return value

    @validator("tags", each_item=True)
    def normalize_tag(cls, value):
        tag = value.strip().lower()
        if not tag:
            raise ValueError("tag must not be blank")
        return tag


class Envelope(GenericModel, Generic[T]):
    data: T
    meta: dict[str, str] = Field(default_factory=dict)
