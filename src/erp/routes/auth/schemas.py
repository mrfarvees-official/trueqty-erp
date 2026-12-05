from pydantic import BaseModel, EmailStr, Field


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    remember: bool = False


class UserOut(BaseModel):
    id: int
    email: str
    role: str | None = None
    features: list[str] = Field(default_factory=list)


class LoginResult(BaseModel):
    user: UserOut
    token: str


def user_out(user) -> UserOut:
    role = getattr(user, "role", None)
    features = getattr(user, "granted_features", getattr(user, "features", ()))
    return UserOut(
        id=user.id,
        email=user.email,
        role=getattr(role, "name", None),
        features=list(features or ()),
    )
