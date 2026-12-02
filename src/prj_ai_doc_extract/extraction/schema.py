"""What we extract: an invoice. The model fills it through structured outputs; Pydantic validates it again."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field


class Line(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)

    @property
    def amount(self) -> Decimal:
        return self.quantity * self.unit_price


class Invoice(BaseModel):
    vendor: str = Field(min_length=1, max_length=200)
    invoice_number: str = Field(min_length=1, max_length=100)
    issue_date: date
    currency: str = Field(pattern=r"^[A-Z]{3}$", description="ISO 4217 code")
    total: Decimal = Field(ge=0)
    lines: list[Line] = Field(default_factory=list)
    confidence: float = Field(
        ge=0, le=1, description="Your confidence that every field is read correctly"
    )
