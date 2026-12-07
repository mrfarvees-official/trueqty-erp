from sqlalchemy import BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import IsolatedBase, SoftDeleteMixin

class Contact(IsolatedBase, SoftDeleteMixin):
    __tablename__ = 'contact'
    
    # These are shared identity references; tenant databases do not FK into the control plane.
    company_id: Mapped[int | None] = mapped_column(BigInteger, index=True, nullable=True)
    branch_id: Mapped[int | None] = mapped_column(BigInteger, index=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, index=True, nullable=True)
    mobile: Mapped[str] = mapped_column(String(20), unique=True)
