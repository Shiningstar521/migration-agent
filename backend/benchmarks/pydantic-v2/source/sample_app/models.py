from typing import Optional

from pydantic import BaseModel, validator


class Customer(BaseModel):
    customer_name: str
    nickname: Optional[str]
    tags: list[str] = []

    @validator("tags", each_item=True)
    def normalize_tag(cls, value):
        if not value.strip():
            raise ValueError("empty tag")
        return value.strip().lower()

    class Config:
        allow_population_by_field_name = True
        alias_generator = lambda name: "".join(
            word.capitalize() if index else word for index, word in enumerate(name.split("_"))
        )


class Purchase(BaseModel):
    quantity: int
    unit_price: float

    @validator("unit_price")
    def validate_price(cls, value):
        if value <= 0:
            raise ValueError("price must be positive")
        return value
