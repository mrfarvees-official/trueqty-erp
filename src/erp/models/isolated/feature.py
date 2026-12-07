from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin

class Feature(IsolatedBase, SoftDeleteMixin):
    __tablename__ = "features"
    
    feature_id: Mapped[int | None] = mapped_column(
        ForeignKey("features.id", ondelete="CASCADE"), index=True, nullable=True
    )
    sub_feature: Mapped[bool] = mapped_column(default=False)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    
    feature: Mapped["Feature | None"] = relationship(remote_side=lambda: [Feature.id])
