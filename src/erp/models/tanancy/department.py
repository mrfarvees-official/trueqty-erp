from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin
from erp.models.tanancy.branch import Branch

class Department(Base, SoftDeleteMixin):
    __tablename__ = 'department'
    
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(300))
    
    branch: Mapped['Branch'] = relationship()