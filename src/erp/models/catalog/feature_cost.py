from sqlalchemy import Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin
from erp.models.catalog.feature import Feature
from erp.models.tenancy.user import User

class FeaturesCost(Base, SoftDeleteMixin):
    __tablename__ = "features_cost"
    
    feature_id: Mapped[int] = mapped_column(ForeignKey("features.id", ondelete="CASCADE"), index=True)
    price: Mapped[int] = mapped_column(Integer(), nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    
    feature: Mapped["Feature"] = relationship()
    user: Mapped["User"] = relationship()