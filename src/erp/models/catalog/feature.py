from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin
from erp.models.catalog.business import Business

class Feature(Base, SoftDeleteMixin):
    __tablename__ = "features"
    
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    feature_id: Mapped[int | None] = mapped_column(
        ForeignKey("features.id", ondelete="CASCADE"), index=True, nullable=True
    )
    sub_feature: Mapped[bool] = mapped_column(default=False)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    
    business: Mapped["Business"] = relationship()
    feature: Mapped["Feature"] = relationship()
