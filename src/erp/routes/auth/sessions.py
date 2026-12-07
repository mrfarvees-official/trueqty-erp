"""HTTP cookie adapters around framework-independent session operations."""
from fastapi import Request, Response
from sqlalchemy.orm import Session

from erp import auth
from erp.models import User, UserSession
from erp.routes.auth.security import COOKIE, cookie_secure, cookie_samesite


def create_session(db: Session, user: User, remember: bool,
                   request: Request, response: Response) -> UserSession:
    session, token = auth.create_session(
        db, user, remember, request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )
    response.set_cookie(
        COOKIE, token, httponly=True, secure=cookie_secure(), samesite=cookie_samesite(), path="/",
        max_age=int((session.expires_at - auth.now()).total_seconds()) if session.remember else None,
    )
    return session


def revoke_session(db: Session, session: UserSession) -> None:
    auth.revoke_session(db, session)


def revoke_user_sessions(db: Session, user_id: int) -> None:
    auth.logout_all(db, user_id)
