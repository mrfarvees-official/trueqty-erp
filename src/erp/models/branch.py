import enum

from sqlalchemy import String, ForeignKey
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, SoftDeleteMixin


class BranchStatus(enum.Enum):
    live = "live"
    stopped = "stopped"

class Branch(Base, SoftDeleteMixin):
    __tablename__ = "branches"
    
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    address: Mapped[str] = mapped_column(String(300), unique=True)
    status: Mapped[BranchStatus] = mapped_column(
        ENUM(
            BranchStatus,
            name="branch_status",
            create_type=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        )
    )
    
    company: Mapped["Company"] = relationship()
