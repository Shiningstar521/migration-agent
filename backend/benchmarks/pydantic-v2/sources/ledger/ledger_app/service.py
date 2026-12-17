from ledger_app.models import Invoice


def _summary(invoice: Invoice) -> dict:
    gross = round(sum(item.quantity * item.unit_price for item in invoice.items), 2)
    discount = round(gross * invoice.discount_percent / 100, 2)
    return {
        "invoiceId": invoice.invoice_id,
        "currency": str(invoice.currency),
        "gross": gross,
        "discount": discount,
        "net": round(gross - discount, 2),
        "skus": [item.sku for item in invoice.items],
        "note": invoice.note,
    }


def invoice_summary(data: dict) -> dict:
    return _summary(Invoice.parse_obj(data))


def apply_discount(data: dict, percent: float) -> dict:
    invoice = Invoice.parse_obj(data)
    invoice.discount_percent = percent
    return _summary(invoice)
