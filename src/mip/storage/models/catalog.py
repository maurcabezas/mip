"""Silver reference catalog models: GeographicMarket and Keyword."""

from __future__ import annotations

import uuid

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from mip.storage.base import Base


class GeographicMarket(Base):
    """ISO country/region market scope."""

    __tablename__ = "geographic_markets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    country_code: Mapped[str] = mapped_column(String(8), nullable=False)
    region_code: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    currency_code: Mapped[str | None] = mapped_column(String(8), nullable=True)

    __table_args__ = (
        UniqueConstraint("country_code", "region_code", name="uq_geographic_markets_code"),
    )


class Keyword(Base):
    """Canonicalised search/signal phrase."""

    __tablename__ = "keywords"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    canonical_text: Mapped[str] = mapped_column(String(255), nullable=False)
    surface_form: Mapped[str] = mapped_column(String(255), nullable=False)
    language_code: Mapped[str] = mapped_column(String(16), nullable=False, default="en")

    __table_args__ = (
        UniqueConstraint("canonical_text", "language_code", name="uq_keywords_canonical_lang"),
    )
