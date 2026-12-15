import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Computed, Float, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPk, str_enum
from app.db.models.enums import PageMethod

if TYPE_CHECKING:
    from app.db.models.document import Document


class Page(UUIDPk, Base):
    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_number"),
        Index("ix_pages_search", "search_vector", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    page_number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[PageMethod] = mapped_column(str_enum(PageMethod))
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    search_vector = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', coalesce(text, ''))", persisted=True)
    )

    document: Mapped["Document"] = relationship(back_populates="pages")
