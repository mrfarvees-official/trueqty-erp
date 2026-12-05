import enum

from sqlalchemy import String
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, SoftDeleteMixin


class CompanyStatus(enum.Enum):
    live = "live"
    stopped = "stopped"

class Company(Base, SoftDeleteMixin):
    __tablename__ = "companies"
    
    name: Mapped[str] = mapped_column(String(255), unique=True)
    status: Mapped[CompanyStatus] = mapped_column(
        ENUM(
            CompanyStatus,
            name='company_status',
            create_type=False,
            values_callable=lambda enum_cls: [member.value for member in enum_cls]
        )
    )
