import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import Membership, Role, User

# tokenUrl powers the "Authorize" button in the /docs page.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession, token: Annotated[str, Depends(oauth2_scheme)]
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    user_id = decode_access_token(token)
    if user_id is None:
        raise credentials_error
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise credentials_error
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_membership(
    db: DbSession,
    user: CurrentUser,
    x_organization_id: Annotated[uuid.UUID | None, Header()] = None,
) -> Membership:
    """Resolves which organization this request acts on.

    Clients send `X-Organization-Id`; without it we use the user's first org.
    A user can never act on an organization they are not a member of.
    """
    query = select(Membership).where(Membership.user_id == user.id)
    if x_organization_id is not None:
        query = query.where(Membership.organization_id == x_organization_id)
    membership = db.scalars(query.order_by(Membership.created_at)).first()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not a member of this organization",
        )
    return membership


CurrentMembership = Annotated[Membership, Depends(get_current_membership)]


def require_roles(*roles: Role):
    """Dependency factory: `Depends(require_roles(Role.owner, Role.admin))`."""

    def checker(membership: CurrentMembership) -> Membership:
        if membership.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your role does not allow this action",
            )
        return membership

    return checker


DataManager = Annotated[Membership, Depends(require_roles(Role.owner, Role.admin))]


def ai_rate_limit(membership: CurrentMembership) -> Membership:
    """Limits AI calls per user (configured by AI_REQUESTS_PER_MINUTE / _PER_DAY; 0 = off)."""
    settings = get_settings()
    key = f"ai:{membership.user_id}"
    limiter.check(key, settings.ai_requests_per_minute, 60)
    limiter.check(key, settings.ai_requests_per_day, 24 * 60 * 60)
    return membership


AIMembership = Annotated[Membership, Depends(ai_rate_limit)]


_TARGET_TYPES = {"DataConnection": "connection", "DashboardTile": "tile", "ReportSchedule": "report",
                 "GlossaryTerm": "glossary_term"}


class Auditor:
    """Records audit events for the current request (who, from which address)."""

    def __init__(self, db: Session, membership: Membership, user: User, ip_address: str | None):
        # Copied now: a member who leaves deletes `membership` during the request.
        self.db, self.organization_id, self.user, self.ip_address = db, membership.organization_id, user, ip_address

    def __call__(self, action: str, target: object | None = None, label: str | None = None, **details) -> None:
        from app.services.audit import record  # avoids an import cycle at startup

        record(
            self.db, self.organization_id, self.user, action,
            target_type=_TARGET_TYPES.get(type(target).__name__, type(target).__name__.lower()) if target else None,
            target_id=getattr(target, "id", None), target_label=label, details=details,
            ip_address=self.ip_address,
        )


def get_auditor(request: Request, db: DbSession, membership: CurrentMembership) -> Auditor:
    return Auditor(db, membership, db.get(User, membership.user_id), client_ip(request))


def client_ip(request: Request) -> str | None:
    """The caller's address. Behind a proxy (Render, Vercel) uvicorn's --proxy-headers puts the
    forwarded address here; X-Forwarded-For itself is never trusted (anyone can send it)."""
    return request.client.host if request.client else None


Audit = Annotated[Auditor, Depends(get_auditor)]
