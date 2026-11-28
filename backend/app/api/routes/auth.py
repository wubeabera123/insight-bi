from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.core.security import create_access_token
from app.schemas.auth import (
    MeResponse,
    OrganizationOut,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.auth import EmailAlreadyRegistered, authenticate, register_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, db: DbSession) -> TokenResponse:
    """Sign up: creates the user and their organization, returns a login token."""
    try:
        user = register_user(db, data)
    except EmailAlreadyRegistered:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/login", response_model=TokenResponse)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession
) -> TokenResponse:
    """Standard OAuth2 password form: `username` is the email."""
    user = authenticate(db, form.username, form.password)
    if user is None:
        # Same message for unknown email and wrong password (no account probing).
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is disabled")
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser) -> MeResponse:
    """The logged-in user and the organizations they belong to."""
    return MeResponse(
        user=UserOut.model_validate(user),
        organizations=[
            OrganizationOut(
                id=m.organization.id,
                name=m.organization.name,
                slug=m.organization.slug,
                role=m.role,
            )
            for m in user.memberships
        ],
    )
