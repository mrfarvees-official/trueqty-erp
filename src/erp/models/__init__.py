from .base import Base, IsolatedBase, ParentBase, SoftDeleteMixin, TimestampMixin
from .enums import AccountStatus

# Tenancy Models
from .tenancy.user import Role, User
from .tenancy.session import UserSession
from .tenancy.company import Company
from .tenancy.branch import Branch
from .tenancy.business import Business
from .tenancy.setting import Setting, DEFAULT_SETTINGS, ensure_default_settings, get_setting, set_setting, delete_setting

# Isolated tenant data has independent SQLAlchemy metadata.
from . import parent as _parent_models  # noqa: F401  (registers ParentBase tables)
from .isolated import Contact, Department, Team, Member
from .isolated import Feature, FeaturesEnabled, FeaturesCost, Package, PackageFeatures

# Queue/scheduler control-plane tables register on Base.metadata for migrations.
from erp.queue import tables as _queue_tables  # noqa: F401

__all__ = [
    "Base",
    "IsolatedBase",
    "ParentBase",
    "SoftDeleteMixin",
    "TimestampMixin",
    "AccountStatus",
    "Role",
    "User",
    "UserSession",
    "Company",
    "Branch",
    "Contact",
    "Department",
    "Team",
    "Member",
    "Setting",
    "DEFAULT_SETTINGS",
    "ensure_default_settings",
    "get_setting",
    "set_setting",
    "delete_setting",
    
    "Business",
    "Feature",
    "FeaturesCost", 
    "FeaturesEnabled",
    "Package",
    "PackageFeatures"
]
