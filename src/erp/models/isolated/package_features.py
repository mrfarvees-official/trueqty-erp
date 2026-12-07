from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin
from erp.models.isolated.package import Package

class PackageFeatures(IsolatedBase, SoftDeleteMixin):
    __tablename__ = "package_features"
    
    package_id: Mapped[int] = mapped_column(ForeignKey("packages.id", ondelete="CASCADE"), index=True)
    feature_id: Mapped[int] = mapped_column(ForeignKey("features.id", ondelete="CASCADE"), index=True)
    
    __table_args__ = (
        UniqueConstraint("package_id", "feature_id", name="uq_packagefeature_package_feature"),
    )
