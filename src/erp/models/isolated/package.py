from sqlalchemy import String, Float, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from erp.models.base import IsolatedBase, SoftDeleteMixin

class Package(IsolatedBase, SoftDeleteMixin):
    __tablename__ = "packages"
    
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    discount: Mapped[float] = mapped_column(Float(2, 2), nullable=True, index=True)
    
    __table_args__ = (
        UniqueConstraint("name", name="uq_package_name"),
    )
    
