from sqlalchemy import BigInteger, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin
from erp.models.isolated.feature import Feature

class FeaturesEnabled(IsolatedBase, SoftDeleteMixin):
    __tablename__ = "features_enabled"
    
    # Shared company and user identifiers are references, not local foreign keys.
    company_id: Mapped[int] = mapped_column(BigInteger, index=True)
    feature_id: Mapped[int] = mapped_column(ForeignKey("features.id", ondelete="CASCADE"), index=True)
    enabled_by: Mapped[int] = mapped_column(BigInteger, index=True)
    
    feature: Mapped["Feature"] = relationship()
    
    
