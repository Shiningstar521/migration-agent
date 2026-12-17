from catalog_app.models import Envelope, Product


def product_fields() -> list[str]:
    return list(Product.__fields__)


def product_payload(data: dict) -> dict:
    return Product.parse_obj(data).dict(by_alias=True)


def load_row(row) -> dict:
    return Product.from_orm(row).dict(by_alias=True)


def envelope_payload(data: dict, meta: dict | None = None) -> dict:
    envelope = Envelope[Product](data=Product.parse_obj(data), meta=meta or {})
    return envelope.dict(by_alias=True)
