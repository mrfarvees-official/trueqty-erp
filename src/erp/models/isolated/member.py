from sqlalchemy import ForeignKey, BigInteger
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import IsolatedBase, SoftDeleteMixin
from erp.models.isolated.team import Team

class Member(IsolatedBase, SoftDeleteMixin):
    __tablename__ = 'members'
    
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    # Global user IDs are stored as references without cross-database FKs.
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    added_by: Mapped[int] = mapped_column(BigInteger, index=True)
