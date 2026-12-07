from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin
from erp.models.tenancy.department import Department

class Team(IsolatedBase, SoftDeleteMixin):
    __tablename__ = 'teams'
    
    department_id: Mapped[int] = mapped_column(ForeignKey("department.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(300))
    
    department: Mapped['Department'] = relationship()
    
