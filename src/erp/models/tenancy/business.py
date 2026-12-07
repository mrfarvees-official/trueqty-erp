from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from erp.models.base import Base, SoftDeleteMixin
from erp.models.tenancy.company import Company

class Business(Base, SoftDeleteMixin):
    """Shared tenant registry entry; credentials remain in environment config."""

    __tablename__ = "businesses"

    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    database_name: Mapped[str] = mapped_column(String(63), unique=True, nullable=False)
    
