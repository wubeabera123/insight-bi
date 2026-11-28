import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import Membership, Organization, Role, User
from app.schemas.auth import RegisterRequest


class EmailAlreadyRegistered(Exception):
    pass


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:80] or "org"


def _unique_slug(db: Session, name: str) -> str:
    base = _slugify(name)
    slug = base
    while db.scalar(select(Organization.id).where(Organization.slug == slug)):
        slug = f"{base}-{uuid.uuid4().hex[:6]}"
    return slug


def register_user(db: Session, data: RegisterRequest) -> User:
    """Creates the user, their organization, and makes them its owner (one transaction)."""
    email = data.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise EmailAlreadyRegistered()

    user = User(
        email=email,
        hashed_password=hash_password(data.password),
        full_name=data.full_name.strip(),
    )
    org = Organization(
        name=data.organization_name.strip(),
        slug=_unique_slug(db, data.organization_name),
    )
    db.add_all([user, org])
    db.add(Membership(user=user, organization=org, role=Role.owner))
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None or not verify_password(password, user.hashed_password):
        return None
    return user
