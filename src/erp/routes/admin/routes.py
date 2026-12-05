from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from erp.routes.auth.deps import require_admin, require_fresh_auth
from erp.routes.auth.sessions import revoke_session
from erp.db import get_db
from erp.models import UserSession

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/sessions")
def list_sessions(
    _admin=Depends(require_admin),
    db: Session = Depends(get_db),
):
    sessions = db.scalars(select(UserSession).order_by(UserSession.created_at.desc())).all()
    return [
        {
            "id": session.id,
            "user_id": session.user_id,
            "created_at": session.created_at,
            "last_seen_at": session.last_seen_at,
            "expires_at": session.expires_at,
            "revoked_at": session.revoked_at,
            "ip": session.ip,
            "user_agent": session.user_agent,
        }
        for session in sessions
    ]


@router.delete("/sessions/{session_id}")
def revoke_session_route(
    session_id: int,
    _admin=Depends(require_fresh_auth),
    db: Session = Depends(get_db),
):
    session = db.get(UserSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    revoke_session(db, session)
    return {"ok": True}
