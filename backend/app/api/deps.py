import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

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
