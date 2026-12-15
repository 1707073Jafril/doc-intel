"""Turn ORM objects into response models, batching the extra lookups list views need."""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.db.models import Document
from app.schemas.document import DocumentDetail, DocumentOut, JobOut
from app.schemas.invoice import InvoiceOut, IssueOut
from app.services import documents as svc


def documents_out(session: Session, docs: Sequence[Document]) -> list[DocumentOut]:
    ids = [d.id for d in docs]
    jobs = svc.latest_jobs(session, ids)
    invoice_counts, issue_counts = svc.counts_by_document(session, ids)
    return [
        DocumentOut.model_validate(d).model_copy(
            update={
                "latest_job": JobOut.model_validate(jobs[d.id]) if d.id in jobs else None,
                "invoice_count": invoice_counts.get(d.id, 0),
                "issue_count": issue_counts.get(d.id, 0),
            }
        )
        for d in docs
    ]


def document_detail(session: Session, doc: Document) -> DocumentDetail:
    base = documents_out(session, [doc])[0]
    return DocumentDetail(
        **base.model_dump(),
        invoices=[InvoiceOut.model_validate(i) for i in doc.invoices],
        document_issues=[IssueOut.model_validate(i) for i in doc.issues if i.invoice_id is None],
        jobs=[JobOut.model_validate(j) for j in doc.jobs],
    )
