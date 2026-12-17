from datetime import date
from typing import Optional

from pydantic import BaseModel, Field, root_validator, validator

from ledger_app.currency import Currency


class LineItem(BaseModel):
    sku: str = Field(..., regex=r"^[A-Z]{3}-\d{3}$")
    quantity: int = Field(..., gt=0)
    unit_price: float = Field(..., gt=0)

    @validator("sku", pre=True)
    def normalize_sku(cls, value):
        if isinstance(value, str):
            return value.strip().upper()
        return value


class Invoice(BaseModel):
    invoice_id: str = Field(..., alias="invoiceId")
    currency: Currency
    issued_on: date
    items: list[LineItem] = Field(..., min_items=1)
    discount_percent: float = 0
    note: Optional[str] = None

    class Config:
        allow_population_by_field_name = True
        anystr_strip_whitespace = True
        validate_assignment = True

    @root_validator
    def check_discount(cls, values):
        discount = values.get("discount_percent", 0)
        if discount < 0 or discount > 50:
            raise ValueError("discount must be between 0 and 50")
        items = values.get("items") or []
        total = sum(item.quantity * item.unit_price for item in items)
        if discount == 50 and total < 100:
            raise ValueError("50% discount requires gross total of at least 100")
        return values
