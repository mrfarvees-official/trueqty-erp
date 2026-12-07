from sqlalchemy import String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from erp.models.base import Base, SoftDeleteMixin
from erp.models.tenancy.user import User
from erp.models.tenancy.team import Team

class Member(Base, SoftDeleteMixin):
    __tablename__ = 'members'
    
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    added_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)