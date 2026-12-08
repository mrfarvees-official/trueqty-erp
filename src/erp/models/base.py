from datetime import datetime

from sqlalchemy import MetaData, BigInteger, DateTime, Identity, event, func
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, with_loader_criteria


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), sort_order=100
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(), sort_order=101
    )


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None, sort_order=102
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def soft_delete(self) -> None:
        self.deleted_at = datetime.now().astimezone()

    def restore(self) -> None:
        self.deleted_at = None


NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase, TimestampMixin):
    """Metadata for the shared control-plane database."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(), primary_key=True, sort_order=-100
    )


class IsolatedBase(DeclarativeBase, TimestampMixin):
    """Metadata for the schema installed independently in each tenant database."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(), primary_key=True, sort_order=-100
    )


class ParentBase(DeclarativeBase, TimestampMixin):
    """Metadata for the owner (parent) company's isolated database only.

    Deliberately separate from ``IsolatedBase`` so parent tables are never created
    in client tenant databases and tenant tables are never mixed into the parent's.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    id: Mapped[int] = mapped_column(
        BigInteger, Identity(), primary_key=True, sort_order=-100
    )


@event.listens_for(Session, "do_orm_execute")
def hide_soft_deleted(state) -> None:
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and not state.execution_options.get("include_deleted", False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(
                SoftDeleteMixin,
                lambda model: model.deleted_at.is_(None),
                include_aliases=True,
            )
        )
