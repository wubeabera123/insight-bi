import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import Membership, Organization, Role, User
from app.schemas.auth import RegisterRequest
from app.services.google_auth import GoogleIdentity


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
    if user is None or user.hashed_password is None:  # Google-only account
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def sign_in_with_google(db: Session, identity: GoogleIdentity) -> tuple[User, bool]:
    """Finds or creates the user for a verified Google identity.

    Returns (user, is_new_user). Matching order:
      1. same Google account (google_sub) -> sign in
      2. same verified email -> link Google to the existing account
         (safe because Google verified the user owns that email)
      3. otherwise -> new user + their own organization (owner)
    Google has verified the email, so the account is marked verified either way.
    """
    user = db.scalar(select(User).where(User.google_sub == identity.sub))
    if user is None:
        user = db.scalar(select(User).where(User.email == identity.email))
        if user is not None:
            if user.email_verified_at is None:
                # Pre-account-takeover guard: someone else may have registered this email
                # (never verified) and set the password. The real owner just proved
                # ownership via Google, so that unproven password must stop working.
                user.hashed_password = None
            user.google_sub = identity.sub
            user.avatar_url = user.avatar_url or identity.picture
    if user is not None:
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(UTC)
        db.commit()
        return user, False

    first_name = identity.full_name.split()[0] if identity.full_name.strip() else "My"
    org_name = f"{first_name}'s workspace"
    user = User(
        email=identity.email,
        hashed_password=None,
        full_name=identity.full_name,
        google_sub=identity.sub,
        avatar_url=identity.picture,
        email_verified_at=datetime.now(UTC),
    )
    org = Organization(name=org_name, slug=_unique_slug(db, org_name))
    db.add_all([user, org])
    db.add(Membership(user=user, organization=org, role=Role.owner))
    db.commit()
    db.refresh(user)
    return user, True
