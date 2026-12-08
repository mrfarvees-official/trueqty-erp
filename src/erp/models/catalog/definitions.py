"""Canonical feature/package catalog, synced into every client tenant by backfill.

Every new product feature MUST be registered here (and nowhere else) in the same
change that implements it. ``erp backfill`` runs ``ensure_feature_catalog`` which
inserts anything missing into each tenant database and never overwrites
user-managed values (prices, discounts, enablement) or revives soft-deleted rows.

Features are unique by ``name``. A sub-feature names its parent in ``parent``.
Packages are unique by ``name`` and list the feature names they include.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class FeatureDef:
    name: str
    parent: str | None = None  # name of the parent feature, making this a sub-feature
    default_price: int | None = None  # initial price only; later changes are user-managed


@dataclass(frozen=True)
class PackageDef:
    name: str
    features: tuple[str, ...] = field(default_factory=tuple)
    discount: float | None = None  # initial discount only; later changes are user-managed


# Parents must be listed before their sub-features.
FEATURES: tuple[FeatureDef, ...] = ()

PACKAGES: tuple[PackageDef, ...] = ()
