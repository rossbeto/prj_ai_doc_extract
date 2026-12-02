"""When does a person have to look? (Pure: checks on a parsed invoice.)"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .schema import Invoice

TOLERANCE = Decimal("0.02")


def issues(invoice: Invoice, *, today: date) -> list[str]:
    found: list[str] = []
    if invoice.lines:
        lines_total = sum((line.amount for line in invoice.lines), Decimal(0))
        if abs(lines_total - invoice.total) > TOLERANCE:
            found.append(f"lines add up to {lines_total}, the total says {invoice.total}")
    if invoice.issue_date > today:
        found.append("the issue date is in the future")
    if invoice.total == 0:
        found.append("the total is zero")
    return found


def needs_review(invoice: Invoice | None, found: list[str], *, min_confidence: float) -> bool:
    return invoice is None or bool(found) or invoice.confidence < min_confidence
