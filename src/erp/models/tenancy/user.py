from sqlalchemy import String, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..base import Base, SoftDeleteMixin
from ..enums import AccountStatus
from .company import Company
from ..catalog.business import Business


class Role(Base, SoftDeleteMixin):
    __tablename__ = "roles"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(255))

    company: Mapped["Company"] = relationship()

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_roles_company_name"),
    )

class User(Base, SoftDeleteMixin):
    __tablename__ = "users"

    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), index=True)
    business_id: Mapped[int | None] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), index=True, nullable=True
    )
    role_id: Mapped[int | None] = mapped_column(ForeignKey("roles.id"), index=True, nullable=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    username: Mapped[str] = mapped_column(String(255))
    password: Mapped[str] = mapped_column(String(255))
    status: Mapped[AccountStatus] = mapped_column(
        ENUM(
            AccountStatus,
            name="user_status",
            create_type=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        )
    )
    
    company: Mapped["Company"] = relationship()
    business: Mapped["Business | None"] = relationship()
    role: Mapped[Role | None] = relationship(foreign_keys=[role_id])
