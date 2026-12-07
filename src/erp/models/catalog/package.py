from sqlalchemy import String, Float, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin

class Package(Base, SoftDeleteMixin):
    __tablename__ = "packages"
    
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    discount: Mapped[float] = mapped_column(Float(2, 2), nullable=True, index=True)
    
    __table_args__ = (
        UniqueConstraint("business_id", "name", name="uq_package_business_feature"),
    )
    
