from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from pydantic import BaseModel

from erp.routes.auth.deps import require_admin, require_fresh_auth, require_owner
from erp.routes.auth.sessions import revoke_session
from erp.db import get_db
from erp.models import Company, UserSession
from erp.models.enums import CompanyStatus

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


class CompanyStatusUpdate(BaseModel):
    status: CompanyStatus


def _company_out(company: Company) -> dict:
    return {
        "id": company.id,
        "name": company.name,
        "status": company.status.value,
        "is_owner": company.is_owner,
    }


@router.get("/companies")
def list_companies(
    _owner=Depends(require_owner),
    db: Session = Depends(get_db),
):
    """List every client company. Owner company admins only."""
    return [_company_out(c) for c in db.scalars(select(Company).order_by(Company.id)).all()]


@router.patch("/companies/{company_id}/status")
def set_company_status(
    company_id: int,
    body: CompanyStatusUpdate,
    owner=Depends(require_owner),
    db: Session = Depends(get_db),
):
    """Start or stop a client company. The owner company cannot be stopped."""
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    if company.is_owner and body.status is not CompanyStatus.live:
        raise HTTPException(status_code=400, detail="The owner company cannot be stopped")
    company.status = body.status
    db.commit()
    return _company_out(company)

