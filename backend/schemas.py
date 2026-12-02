from datetime import date
from decimal import Decimal
from pydantic import BaseModel, Field
class Item(BaseModel):
    description: str
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None
class Evidence(BaseModel):
    field: str
    page: int = Field(ge=1)
    source_text: str
class Invoice(BaseModel):
    number: str | None = None
    vendor_name: str | None = None
    invoice_date: date | None = None
    po_reference: str | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    tax_inclusive: bool | None = None
    ambiguous: bool = False
    items: list[Item] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
class Review(BaseModel):
    invoice: Invoice
    confirmed_po: str | None = None
    reason: str = Field(min_length=10)
