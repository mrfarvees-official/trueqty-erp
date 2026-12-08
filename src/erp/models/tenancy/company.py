from sqlalchemy import Boolean, Index, String, false, text
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, SoftDeleteMixin
from ..enums import CompanyStatus

class Company(Base, SoftDeleteMixin):
    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(255), unique=True)
    status: Mapped[CompanyStatus] = mapped_column(
        ENUM(
            CompanyStatus,
            name='company_status',
            create_type=False,
            values_callable=lambda enum_cls: [member.value for member in  enum_cls]
        )
    )
    # The owner company operates the platform and manages every client company.
    is_owner: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    __table_args__ = (
        Index(
            "uq_companies_single_owner",
            "is_owner",
            unique=True,
            postgresql_where=text("is_owner"),
        ),
    )
