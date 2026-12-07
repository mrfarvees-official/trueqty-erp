"""Compatibility import; tenant-owned contacts are isolated per database."""
from erp.models.isolated.contact import Contact

__all__ = ["Contact"]
