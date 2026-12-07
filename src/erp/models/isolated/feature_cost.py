from sqlalchemy import BigInteger, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin
from erp.models.isolated.feature import Feature

class FeaturesCost(IsolatedBase, SoftDeleteMixin):
    __tablename__ = "features_cost"
    
    feature_id: Mapped[int] = mapped_column(ForeignKey("features.id", ondelete="CASCADE"), index=True)
    price: Mapped[int] = mapped_column(Integer(), nullable=False)
    # Global user identifier; no cross-database foreign key.
    updated_by: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    
    feature: Mapped["Feature"] = relationship()
