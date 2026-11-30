from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.core.security import create_access_token
from app.schemas.auth import (
    AuthProviders,
    GoogleSignInRequest,
    GoogleTokenResponse,
    MeResponse,
    OrganizationOut,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.auth import (
    EmailAlreadyRegistered,
    authenticate,
    register_user,
    sign_in_with_google,
)
from app.services.google_auth import GoogleAuthError, verify_google_credential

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


@router.get("/providers", response_model=AuthProviders)
def providers() -> AuthProviders:
    """Which sign-in methods are enabled (the frontend shows buttons accordingly)."""
    client_id = get_settings().google_client_id.strip()
    return AuthProviders(google=bool(client_id), google_client_id=client_id or None)


@router.post("/google", response_model=GoogleTokenResponse)
def google_sign_in(data: GoogleSignInRequest, db: DbSession) -> GoogleTokenResponse:
    """Sign in (or sign up) with a Google ID token from the "Sign in with Google" button."""
    client_id = get_settings().google_client_id.strip()
    if not client_id:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in is not configured")
    try:
        identity = verify_google_credential(data.credential, client_id)
    except GoogleAuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc))

    user, is_new = sign_in_with_google(db, identity)
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is disabled")
    token, expires_in = create_access_token(user.id)
    return GoogleTokenResponse(access_token=token, expires_in=expires_in, is_new_user=is_new)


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
