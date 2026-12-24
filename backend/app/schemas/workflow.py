from typing import Literal, Optional

from pydantic import BaseModel


class InvoiceData(BaseModel):
    """Fields extracted from an invoice. Every key is required; null means the invoice does not state it."""
    vendor_name: Optional[str]
    invoice_date: Optional[str]
    total_amount: Optional[str]
    tax_amount: Optional[str]

    # The model sometimes returns amounts as JSON numbers
    model_config = {"coerce_numbers_to_str": True}


class DiffSegment(BaseModel):
    """Part of a clause; the changed parts are highlighted."""
    text: str
    changed: bool


class DiffClause(BaseModel):
    number: str
    section: str
    page: int
    segments: list[DiffSegment]


class DiffChange(BaseModel):
    """old is null for an added clause and new is null for a removed one."""
    old: Optional[DiffClause]
    new: Optional[DiffClause]
    explanation: Optional[str] = None
    favors: Optional[str] = None
    impact: Optional[Literal["high", "medium", "low"]] = None


class ContractDiff(BaseModel):
    changes: list[DiffChange]
    unchanged_count: int
    renumbered_count: int
    notice: Optional[str] = None
