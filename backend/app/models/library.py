"""«Материалы» (owner, 03.12.2026): the school's shared folders with the books' audio, video and PDFs. Staff upload
through the site; the files lie on the server's disk beside the database, so database backups do not carry them."""

from sqlalchemy import BigInteger, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import ArchiveMixin, Base, IdMixin, TimestampMixin
from app.models._types import fk


class LibraryFolder(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "library_folders"

    parent_id: Mapped[int | None] = fk("library_folders.id", nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    created_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)


class LibraryFile(IdMixin, TimestampMixin, ArchiveMixin, Base):
    __tablename__ = "library_files"

    folder_id: Mapped[int | None] = fk("library_folders.id", nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    ext: Mapped[str] = mapped_column(String(8))
    size: Mapped[int] = mapped_column(BigInteger)
    received: Mapped[int] = mapped_column(BigInteger, default=0)  # bytes that have arrived; the file is sent in pieces
    ready: Mapped[bool] = mapped_column(Boolean, default=False)
    key: Mapped[str] = mapped_column(String(80), unique=True)  # the file's name in storage_dir/materials
    created_by: Mapped[int | None] = fk("users.id", nullable=True, index=False)
