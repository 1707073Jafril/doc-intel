from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.db.models import Invoice, Severity
from app.pipeline.validation.rules import Issue


def find_duplicates(session: Session, invoice: Invoice) -> list[Invoice]:
    """Other invoices with the same supplier + number, or same supplier + date + total."""
    conditions = []
    if invoice.invoice_number_key:
        same_number = Invoice.invoice_number_key == invoice.invoice_number_key
        if invoice.supplier_key:
            # Supplier names are often missing on one side, so a null supplier still matches.
            same_number = and_(
                same_number,
                or_(Invoice.supplier_key == invoice.supplier_key, Invoice.supplier_key.is_(None)),
            )
        conditions.append(same_number)
    if invoice.supplier_key and invoice.invoice_date and invoice.total is not None:
        conditions.append(
            and_(
                Invoice.supplier_key == invoice.supplier_key,
                Invoice.invoice_date == invoice.invoice_date,
                Invoice.total == invoice.total,
            )
        )
    if not conditions:
        return []

    stmt = (
        select(Invoice)
        .where(or_(*conditions), Invoice.id != invoice.id)
        .order_by(Invoice.created_at)
        .limit(5)
    )
    return list(session.scalars(stmt))


def duplicate_issues(invoice: Invoice, duplicates: list[Invoice]) -> list[Issue]:
    """Same number → error. Different number but same supplier/date/total → warning."""
    same_number = [d for d in duplicates if d.invoice_number_key == invoice.invoice_number_key]
    lookalikes = [d for d in duplicates if d not in same_number]
    issues = []
    if same_number:
        issues.append(
            Issue(
                "duplicate_invoice",
                Severity.ERROR,
                f"Invoice number already seen {_where(invoice, same_number)}",
                "invoice_number",
            )
        )
    if lookalikes:
        numbers = ", ".join(d.invoice_number or "?" for d in lookalikes[:3])
        issues.append(
            Issue(
                "possible_duplicate",
                Severity.WARNING,
                f"Same supplier, date and total as {numbers} {_where(invoice, lookalikes)}",
                "total",
            )
        )
    return issues


def _where(invoice: Invoice, others: list[Invoice]) -> str:
    external = {str(d.document_id) for d in others if d.document_id != invoice.document_id}
    if not external:
        return "elsewhere in this document"
    return f"in {len(external)} other document{'s' if len(external) > 1 else ''}"
