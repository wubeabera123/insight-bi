from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import create_access_token
from app.schemas.auth import (
    AuthProviders,
    GoogleSignInRequest,
    GoogleTokenResponse,
    MeResponse,
    MessageResponse,
    OrganizationOut,
    RegisterRequest,
    RegisterResponse,
    ResendVerificationRequest,
    TokenResponse,
    UserOut,
    VerifyEmailRequest,
)
from app.services.auth import (
    EmailAlreadyRegistered,
    authenticate,
    register_user,
    sign_in_with_google,
)
from app.services.google_auth import GoogleAuthError, verify_google_credential
from app.services.verification import (
    InvalidVerificationLink,
    confirm_email,
    find_unverified_password_user,
    send_verification_email,
)

HOUR = 60 * 60
RESEND_MESSAGE = "If an unverified account exists for that email, a new link is on its way."


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
def register(
    data: RegisterRequest, db: DbSession, request: Request, background: BackgroundTasks
) -> RegisterResponse:
    """Sign up: creates the user and their organization, then emails a verification link.

    No login token yet: the account works once the email address is confirmed.
    """
    limiter.check(f"register:{_client_ip(request)}", 10, HOUR)  # emails cost quota: no bulk sign-ups
    try:
        user = register_user(db, data)
    except EmailAlreadyRegistered:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered")
    background.add_task(send_verification_email, user)  # respond fast; send after
    return RegisterResponse(
        email=user.email, message="Check your inbox for a link to confirm your email address."
    )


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
    if not user.is_email_verified:
        # Only reachable with the right password, so it reveals nothing to strangers.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail={"code": "email_not_verified", "message": "Please confirm your email address first."},
        )
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/verify-email", response_model=TokenResponse)
def verify_email(data: VerifyEmailRequest, db: DbSession) -> TokenResponse:
    """Confirms the email from the link in the verification email, and logs the user in."""
    try:
        user = confirm_email(db, data.token)
    except InvalidVerificationLink as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is disabled")
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.post("/resend-verification", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED)
def resend_verification(
    data: ResendVerificationRequest, db: DbSession, request: Request, background: BackgroundTasks
) -> MessageResponse:
    """Sends a new link. Always the same answer, so it can't be used to discover accounts."""
    email = data.email.lower()
    limiter.check(f"resend-ip:{_client_ip(request)}", 10, HOUR)
    limiter.check(f"resend-email:{email}", 3, HOUR)  # don't let anyone flood an inbox
    user = find_unverified_password_user(db, email)
    if user is not None:
        background.add_task(send_verification_email, user)
    return MessageResponse(message=RESEND_MESSAGE)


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
