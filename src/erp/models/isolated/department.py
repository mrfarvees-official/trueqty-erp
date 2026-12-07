from sqlalchemy import BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from erp.models.base import IsolatedBase, SoftDeleteMixin

class Department(IsolatedBase, SoftDeleteMixin):
    __tablename__ = 'department'
    
    branch_id: Mapped[int] = mapped_column(BigInteger, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(300))
