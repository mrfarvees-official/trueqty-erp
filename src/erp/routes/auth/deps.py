from fastapi import Depends, HTTPException

from erp import auth
from erp.models import User, UserSession
from erp.routes.auth.routes import current_session


def current_user(session: UserSession = Depends(current_session)) -> User:
    return session.user


def require_admin(session: UserSession = Depends(current_session)) -> UserSession:
    if not auth.is_admin(session.user):
        raise HTTPException(status_code=403, detail="Admins only")
    return session


def require_owner(session: UserSession = Depends(require_admin)) -> UserSession:
    if not auth.is_owner_admin(session.user):
        raise HTTPException(status_code=403, detail="Owner company admins only")
    return session


def require_fresh_auth(session: UserSession = Depends(require_admin)) -> UserSession:
    if not auth.is_fresh(session):
        raise HTTPException(status_code=401, detail="Re-authentication required")
    return session
