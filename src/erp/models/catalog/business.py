from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from erp.models.base import Base, SoftDeleteMixin
from erp.models.tenancy.company import Company

class Business(Base, SoftDeleteMixin):
    __tablename__ = 'businesses'
    
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    