from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin
from erp.models.tenancy.company import Company
from erp.models.tenancy.user import User
from erp.models.catalog.feature import Feature

class FeaturesEnabled(Base, SoftDeleteMixin):
    __tablename__ = "features_enabled"
    
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    feature_id: Mapped[int] = mapped_column(ForeignKey("features.id", ondelete="CASCADE"), index=True)
    enabled_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    
    company: Mapped["Company"] = relationship()
    user: Mapped["User"] = relationship()
    feature: Mapped["Feature"] = relationship()
    
    