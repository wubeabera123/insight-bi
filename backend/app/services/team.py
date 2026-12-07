"""Team management: members, roles, and email invitations.

Role rules (the organization must always keep at least one owner):
- owner: invite, change anyone's role (including making owners), remove anyone.
- admin: invite (as member or admin), change members <-> admins, remove members and admins;
  can't change or remove owners, and can't make owners.
- member: sees the team, can leave.

Removing someone takes effect on their next request: every API call looks the membership up.
Their reports and alerts emails stop too (only current members receive them).
"""

import hashlib
import html
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.email import EmailError, send_email
from app.core.security import hash_password
from app.models import Invitation, Membership, Organization, Role, User

log = logging.getLogger("insightbi.team")

INVITE_DAYS = 7
MAX_MEMBERS = 50
MAX_PENDING_INVITES = 50
INVITES_PER_HOUR = 20  # per organization: invitation emails cost the email provider's quota
RESEND_COOLDOWN = timedelta(seconds=60)
INVITABLE_ROLES = (Role.admin.value, Role.member.value)


class TeamError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------- members ----------

@dataclass
class Member:
    membership: Membership
    user: User


def list_members(db: Session, organization_id: uuid.UUID) -> list[Member]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == organization_id)
        .order_by(Membership.created_at)
    ).all()
    return [Member(m, u) for m, u in rows]


def _membership(db: Session, organization_id: uuid.UUID, membership_id: uuid.UUID) -> Membership:
    membership = db.scalar(
        select(Membership).where(Membership.id == membership_id, Membership.organization_id == organization_id)
    )
    if membership is None:
        raise TeamError("Member not found", 404)
    return membership


def _owner_count(db: Session, organization_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(Membership)
        .where(Membership.organization_id == organization_id, Membership.role == Role.owner)
    )


def _may_manage(actor: Membership, target: Membership) -> None:
    if actor.role == Role.member:
        raise TeamError("Only owners and admins can manage the team", 403)
    if actor.role == Role.owner:
        return
    if actor.role == Role.admin and target.role != Role.owner:
        return
    raise TeamError("Only an owner can change or remove an owner", 403)


def change_role(db: Session, actor: Membership, membership_id: uuid.UUID, role: Role) -> Membership:
    target = _membership(db, actor.organization_id, membership_id)
    _may_manage(actor, target)
    if role == Role.owner and actor.role != Role.owner:
        raise TeamError("Only an owner can make someone an owner", 403)
    if target.role == Role.owner and role != Role.owner and _owner_count(db, actor.organization_id) <= 1:
        raise TeamError("The organization needs at least one owner. Make someone else an owner first.", 409)
    target.role = role
    db.commit()
    db.refresh(target)
    return target


def remove_member(db: Session, actor: Membership, membership_id: uuid.UUID) -> None:
    target = _membership(db, actor.organization_id, membership_id)
    if target.id != actor.id:  # leaving is always allowed (except for the last owner, below)
        _may_manage(actor, target)
    if target.role == Role.owner and _owner_count(db, actor.organization_id) <= 1:
        raise TeamError("The last owner can't leave. Make someone else an owner first.", 409)
    db.delete(target)
    db.commit()


# ---------- invitations ----------

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token(invitation: Invitation, now: datetime) -> str:
    token = secrets.token_urlsafe(32)
    invitation.token_hash = _hash(token)
    invitation.expires_at = now + timedelta(days=INVITE_DAYS)
    invitation.last_sent_at = now
    return token


def is_pending(invitation: Invitation, now: datetime | None = None) -> bool:
    return invitation.accepted_at is None and invitation.expires_at > (now or datetime.now(UTC))


def list_invitations(db: Session, organization_id: uuid.UUID) -> list[Invitation]:
    """Not yet accepted (expired ones included, so they can be resent)."""
    return list(db.scalars(
        select(Invitation)
        .where(Invitation.organization_id == organization_id, Invitation.accepted_at.is_(None))
        .order_by(Invitation.created_at.desc())
    ))


def invite(db: Session, actor: Membership, email: str, role: str) -> tuple[Invitation, str]:
    """Creates (or refreshes) the invitation; returns it with the raw token for the email."""
    email = email.strip().lower()
    if role not in INVITABLE_ROLES:
        raise TeamError("Invite people as admin or member; make them owner after they join")
    org_id = actor.organization_id
    if db.scalar(
        select(Membership.id).join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == org_id, User.email == email)
    ):
        raise TeamError(f"{email} is already a member", 409)
    if len(list_members(db, org_id)) >= MAX_MEMBERS:
        raise TeamError(f"An organization can have at most {MAX_MEMBERS} members", 403)

    now = datetime.now(UTC)
    recent = db.scalar(
        select(func.count()).select_from(Invitation)
        .where(Invitation.organization_id == org_id, Invitation.last_sent_at > now - timedelta(hours=1))
    )
    if recent >= INVITES_PER_HOUR:
        raise TeamError(f"At most {INVITES_PER_HOUR} invitations per hour. Try again later.", 429)

    invitation = db.scalar(select(Invitation).where(Invitation.organization_id == org_id, Invitation.email == email))
    if invitation is None:
        pending = db.scalar(
            select(func.count()).select_from(Invitation)
            .where(Invitation.organization_id == org_id, Invitation.accepted_at.is_(None))
        )
        if pending >= MAX_PENDING_INVITES:
            raise TeamError(f"At most {MAX_PENDING_INVITES} open invitations. Revoke some first.", 403)
        invitation = Invitation(organization_id=org_id, email=email)
        db.add(invitation)
    elif invitation.last_sent_at and now - invitation.last_sent_at < RESEND_COOLDOWN:
        raise TeamError("An invitation was just sent to this address. Wait a minute.", 429)
    invitation.role = role
    invitation.invited_by_id = actor.user_id
    invitation.accepted_at = invitation.accepted_by_id = None  # someone who left can be re-invited
    token = _new_token(invitation, now)
    db.commit()
    db.refresh(invitation)
    return invitation, token


def resend(db: Session, actor: Membership, invitation_id: uuid.UUID) -> tuple[Invitation, str]:
    invitation = get_invitation(db, actor.organization_id, invitation_id)
    return invite(db, actor, invitation.email, invitation.role)


def get_invitation(db: Session, organization_id: uuid.UUID, invitation_id: uuid.UUID) -> Invitation:
    invitation = db.scalar(
        select(Invitation).where(Invitation.id == invitation_id, Invitation.organization_id == organization_id)
    )
    if invitation is None:
        raise TeamError("Invitation not found", 404)
    return invitation


def revoke(db: Session, actor: Membership, invitation_id: uuid.UUID) -> None:
    db.delete(get_invitation(db, actor.organization_id, invitation_id))
    db.commit()


def invitation_email(invitation: Invitation, token: str, org_name: str, inviter: str) -> tuple[str, str, str]:
    link = f"{get_settings().frontend_url.rstrip('/')}/invite?token={token}"
    role = "an admin" if invitation.role == "admin" else "a member"
    subject = f"{inviter} invited you to {org_name} on InsightBI"
    text = (f"{inviter} invited you to join {org_name} on InsightBI as {role}.\n\n"
            f"InsightBI answers business questions about your company's data in plain English.\n\n"
            f"Accept the invitation: {link}\n\nThe link expires in {INVITE_DAYS} days. "
            f"If you weren't expecting this, ignore this email.")
    e = html.escape
    body = f"""<!DOCTYPE html>
<html><body style="margin:0;padding:24px;background:#f6f7f9;font-family:Arial,Helvetica,sans-serif;color:#111318">
  <table role="presentation" width="100%" style="max-width:480px;margin:0 auto;background:#ffffff;border:1px solid #e4e6eb;border-radius:12px">
    <tr><td style="padding:28px">
      <p style="margin:0 0 16px;font-size:18px;font-weight:bold">InsightBI</p>
      <p style="margin:0 0 12px">{e(inviter)} invited you to join <strong>{e(org_name)}</strong> as {role}.</p>
      <p style="margin:0 0 20px;color:#52555e">InsightBI answers business questions about your company's data in plain English.</p>
      <p style="margin:0 0 20px">
        <a href="{e(link, quote=True)}" style="display:inline-block;background:#2a78d6;color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:bold">Accept invitation</a>
      </p>
      <p style="margin:16px 0 0;font-size:13px;color:#868a94">The link expires in {INVITE_DAYS} days. If you weren't expecting this, ignore this email.</p>
    </td></tr>
  </table>
</body></html>"""
    return subject, text, body


def send_invitation(invitation_id: uuid.UUID, token: str) -> None:
    """Runs after the response (background task), with its own database session."""
    from app.db.session import SessionLocal  # local import: keeps this module easy to test

    with SessionLocal() as db:
        invitation = db.get(Invitation, invitation_id)
        if invitation is None:
            return
        org = db.get(Organization, invitation.organization_id)
        inviter = db.get(User, invitation.invited_by_id) if invitation.invited_by_id else None
        subject, text, body = invitation_email(
            invitation, token, org.name if org else "an organization", inviter.full_name if inviter else "Someone"
        )
        try:
            send_email(invitation.email, subject, text, body)
        except EmailError as exc:
            log.error("Invitation %s failed: %s", invitation.id, exc)


# ---------- accepting ----------

def find_by_token(db: Session, token: str) -> Invitation:
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == _hash(token)))
    if invitation is None:
        raise TeamError("This invitation link is invalid or was replaced by a newer one", 404)
    if invitation.accepted_at is not None:
        raise TeamError("This invitation was already used", 410)
    if invitation.expires_at <= datetime.now(UTC):
        raise TeamError("This invitation has expired. Ask for a new one.", 410)
    return invitation


def _join(db: Session, invitation: Invitation, user: User) -> Membership:
    membership = db.scalar(
        select(Membership).where(
            Membership.organization_id == invitation.organization_id, Membership.user_id == user.id
        )
    )
    if membership is None:
        membership = Membership(user_id=user.id, organization_id=invitation.organization_id,
                                role=Role(invitation.role))
        db.add(membership)
    invitation.accepted_at = datetime.now(UTC)
    invitation.accepted_by_id = user.id
    db.commit()
    db.refresh(membership)
    return membership


def accept(db: Session, user: User, token: str) -> Membership:
    """A signed-in user accepts. The invitation is for one email address only."""
    invitation = find_by_token(db, token)
    if user.email.lower() != invitation.email:
        raise TeamError(f"This invitation is for {invitation.email}. Sign in with that account to accept it.", 403)
    return _join(db, invitation, user)


def register_and_accept(db: Session, token: str, full_name: str, password: str) -> tuple[User, Membership]:
    """Creates the account from the invitation and joins (no separate workspace).

    The email counts as confirmed: the invitation link was delivered to that inbox.
    """
    invitation = find_by_token(db, token)
    if db.scalar(select(User.id).where(User.email == invitation.email)):
        raise TeamError("An account with this email already exists. Log in to accept.", 409)
    user = User(email=invitation.email, full_name=full_name.strip(), hashed_password=hash_password(password),
                email_verified_at=datetime.now(UTC))
    db.add(user)
    db.flush()
    return user, _join(db, invitation, user)


def account_exists(db: Session, email: str) -> bool:
    return db.scalar(select(User.id).where(User.email == email)) is not None
