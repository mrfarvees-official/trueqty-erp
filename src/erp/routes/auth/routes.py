from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from sqlalchemy.orm import Session

from erp import auth as auth_logic
from erp.db import get_db
from erp.models import UserSession
from erp.routes.auth.schemas import LoginIn, LoginResult, user_out
from erp.routes.auth.security import COOKIE, cookie_secure

router = APIRouter(prefix="/auth", tags=["auth"])


def _token(authorization: str | None, sid: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return sid


def current_session(
    authorization: str | None = Header(default=None),
    sid: str | None = Cookie(default=None, alias=COOKIE),
    db: Session = Depends(get_db),
) -> UserSession:
    token = _token(authorization, sid)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        auth_logic.resume(db, token)
        return auth_logic.get_session(db, token)
    except auth_logic.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.post("/login", response_model=LoginResult)
def login(payload: LoginIn, request: Request, response: Response,
          db: Session = Depends(get_db)):
    try:
        user, token = auth_logic.login(
            db, str(payload.email), payload.password, payload.remember,
            request.client.host if request.client else None,
            request.headers.get("user-agent"),
        )
    except auth_logic.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    session = auth_logic.get_session(db, token)
    response.set_cookie(
        COOKIE, token, httponly=True, secure=cookie_secure(db), samesite="lax", path="/",
        max_age=int((session.expires_at - auth_logic.now()).total_seconds()) if session.remember else None,
    )
    return LoginResult(user=user_out(user), token=token)


@router.post("/logout")
def logout(response: Response, session: UserSession = Depends(current_session),
           authorization: str | None = Header(default=None),
           sid: str | None = Cookie(default=None, alias=COOKIE),
           db: Session = Depends(get_db)):
    auth_logic.logout(db, _token(authorization, sid))
    response.delete_cookie(COOKIE, path="/", secure=cookie_secure(db), httponly=True, samesite="lax")
    return {"ok": True}


@router.post("/logout-all")
def logout_all(response: Response, session: UserSession = Depends(current_session),
               db: Session = Depends(get_db)):
    auth_logic.logout_all(db, session.user_id)
    response.delete_cookie(COOKIE, path="/", secure=cookie_secure(db), httponly=True, samesite="lax")
    return {"ok": True}


@router.get("/me")
def me(session: UserSession = Depends(current_session)):
    return user_out(session.user)


@router.post("/reauth")
def reauth(payload: LoginIn, session: UserSession = Depends(current_session),
           authorization: str | None = Header(default=None),
           sid: str | None = Cookie(default=None, alias=COOKIE),
           db: Session = Depends(get_db)):
    user = session.user
    if str(payload.email).strip().lower() != user.email.strip().lower():
        raise HTTPException(status_code=401, detail="Invalid email or password")
    try:
        auth_logic.reauth(db, _token(authorization, sid), payload.password)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except auth_logic.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return {"ok": True}
