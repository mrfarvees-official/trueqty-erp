from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, SoftDeleteMixin
from .company import Company
from .branch import Branch
from .user import User

class Contact(Base, SoftDeleteMixin):
    __tablename__ = 'contact'
    
    company_id: Mapped[int | None] = mapped_column(ForeignKey('companies.id'), index=True, nullable=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey('branches.id'), index=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), index=True, nullable=True)
    mobile: Mapped[str] = mapped_column(String(20), unique=True)
    
    company: Mapped['Company'] = relationship()
    branch: Mapped['Branch'] = relationship()
    user: Mapped['User'] = relationship()
