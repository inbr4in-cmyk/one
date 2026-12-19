"""«О нас» and «Новости и объявления» (owner, 04.12.2026)."""

from sqlalchemy import Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import DT, Json, fk


class AboutDoc(IdMixin, TimestampMixin, ArchiveMixin, Base):
    """A Word file shown on the «О нас» page. The file is read once, when it is uploaded: its headings, paragraphs,
    lists, tables and links are kept as blocks and drawn by the page in the school's own design."""
    __tablename__ = "about_docs"

    title: Mapped[str] = mapped_column(String(200))
    file_name: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    blocks: Mapped[Json]
    created_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)


class NewsPost(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "news_posts"

    kind: Mapped[str] = mapped_column(String(16), default="news")  # news | announcement
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    audience: Mapped[str] = mapped_column(String(16), default="all")  # all | staff | clients (students and parents)
    branch_id: Mapped[int | None] = fk("branches.id", nullable=True)  # empty = every branch
    published_at: Mapped[DT]
    author_id: Mapped[int | None] = fk("users.id", nullable=True, index=False)
    # photos and files of the post: [{"key": name in the file storage, "name": file name, "size": bytes}]
    files: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")
