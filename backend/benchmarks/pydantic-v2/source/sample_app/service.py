from sample_app.models import Customer, Purchase


def customer_payload(data: dict) -> dict:
    return Customer.parse_obj(data).dict(by_alias=True)


def purchase_total(data: dict) -> float:
    order = Purchase.parse_obj(data)
    return round(order.quantity * order.unit_price, 2)
