"""Compatibility import; tenant registration now lives in tenancy."""
from erp.models.tenancy.business import Business

__all__ = ["Business"]
