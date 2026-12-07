import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status

from app.api.deps import Audit, CurrentMembership, CurrentUser, DataManager, DbSession, client_ip
from app.core.security import create_access_token
from app.models import Invitation, Membership, Organization, User
from app.schemas.team import (
    InvitationOut,
    InviteIn,
    InviteInfo,
    InviteRegisterIn,
    InviteTokenIn,
    JoinedOut,
    MemberOut,
    RoleIn,
)
from app.services import audit
from app.services import team as svc

router = APIRouter(prefix="/team", tags=["team"])


def _http(exc: svc.TeamError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _invitation_out(db: DbSession, invitation: Invitation) -> InvitationOut:
    inviter = db.get(User, invitation.invited_by_id) if invitation.invited_by_id else None
    return InvitationOut(
        id=invitation.id, email=invitation.email, role=invitation.role,
        invited_by=inviter.full_name if inviter else None, sent_at=invitation.last_sent_at,
        expires_at=invitation.expires_at, expired=invitation.expires_at <= datetime.now(UTC),
    )


def _person(user: User | None) -> str | None:
    return f"{user.full_name} ({user.email})" if user else None


def _role_of(db: DbSession, membership: Membership, membership_id: uuid.UUID):
    target = db.get(Membership, membership_id)
    return target.role if target and target.organization_id == membership.organization_id else None


def _joined(db: DbSession, joined: Membership, user: User, request: Request) -> None:
    audit.record(db, joined.organization_id, user, "member.joined", target_type="user", target_id=user.id,
                 target_label=_person(user), details={"role": joined.role.value}, ip_address=client_ip(request))


# ---------- members ----------

@router.get("/members", response_model=list[MemberOut])
def members(db: DbSession, membership: CurrentMembership) -> list[MemberOut]:
    """Everyone in your organization (any member can see the team)."""
    return [
        MemberOut(id=m.membership.id, user_id=m.user.id, email=m.user.email, full_name=m.user.full_name,
                  role=m.membership.role, joined_at=m.membership.created_at, is_you=m.user.id == membership.user_id)
        for m in svc.list_members(db, membership.organization_id)
    ]


@router.patch("/members/{membership_id}", response_model=MemberOut)
def change_role(
    membership_id: uuid.UUID, data: RoleIn, db: DbSession, membership: DataManager, record: Audit
) -> MemberOut:
    before = _role_of(db, membership, membership_id)
    try:
        changed = svc.change_role(db, membership, membership_id, data.role)
    except svc.TeamError as exc:
        raise _http(exc)
    user = db.get(User, changed.user_id)
    if before != changed.role:
        record("member.role_changed", user, _person(user), **{"from": before.value, "to": changed.role.value})
    return MemberOut(id=changed.id, user_id=user.id, email=user.email, full_name=user.full_name, role=changed.role,
                     joined_at=changed.created_at, is_you=user.id == membership.user_id)


@router.delete("/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(membership_id: uuid.UUID, db: DbSession, membership: CurrentMembership, record: Audit) -> None:
    """Remove someone (owners/admins), or leave the organization (your own membership id)."""
    leaving = membership_id == membership.id
    target = db.get(Membership, membership_id)
    user = db.get(User, target.user_id) if target and target.organization_id == membership.organization_id else None
    try:
        svc.remove_member(db, membership, membership_id)
    except svc.TeamError as exc:
        raise _http(exc)
    record("member.left" if leaving else "member.removed", user, _person(user))


# ---------- invitations (owners and admins) ----------

@router.get("/invitations", response_model=list[InvitationOut])
def invitations(db: DbSession, membership: DataManager) -> list[InvitationOut]:
    return [_invitation_out(db, i) for i in svc.list_invitations(db, membership.organization_id)]


@router.post("/invitations", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
def invite(
    data: InviteIn, db: DbSession, membership: DataManager, background: BackgroundTasks, record: Audit
) -> InvitationOut:
    """Email someone an invitation link (valid 7 days). Inviting the same address again sends a new link."""
    try:
        invitation, token = svc.invite(db, membership, data.email, data.role)
    except svc.TeamError as exc:
        raise _http(exc)
    record("member.invited", invitation, invitation.email, role=invitation.role)
    background.add_task(svc.send_invitation, invitation.id, token)
    return _invitation_out(db, invitation)


@router.post("/invitations/{invitation_id}/resend", response_model=InvitationOut)
def resend(
    invitation_id: uuid.UUID, db: DbSession, membership: DataManager, background: BackgroundTasks, record: Audit
) -> InvitationOut:
    try:
        invitation, token = svc.resend(db, membership, invitation_id)
    except svc.TeamError as exc:
        raise _http(exc)
    record("member.invitation_resent", invitation, invitation.email)
    background.add_task(svc.send_invitation, invitation.id, token)
    return _invitation_out(db, invitation)


@router.delete("/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke(invitation_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    try:
        invitation = svc.get_invitation(db, membership.organization_id, invitation_id)
        email = invitation.email
        svc.revoke(db, membership, invitation_id)
    except svc.TeamError as exc:
        raise _http(exc)
    record("member.invitation_revoked", invitation, email)


# ---------- the invited person (token in the body, never in a URL the server logs) ----------

@router.post("/invite/lookup", response_model=InviteInfo)
def lookup(data: InviteTokenIn, db: DbSession) -> InviteInfo:
    """What the invitation link is for (no sign-in needed: the token is the permission)."""
    try:
        invitation = svc.find_by_token(db, data.token)
    except svc.TeamError as exc:
        raise _http(exc)
    org = db.get(Organization, invitation.organization_id)
    inviter = db.get(User, invitation.invited_by_id) if invitation.invited_by_id else None
    return InviteInfo(organization=org.name, email=invitation.email, role=invitation.role,
                      invited_by=inviter.full_name if inviter else None,
                      account_exists=svc.account_exists(db, invitation.email))


@router.post("/invite/accept", response_model=JoinedOut)
def accept(data: InviteTokenIn, db: DbSession, user: CurrentUser, request: Request) -> JoinedOut:
    """Join with the account you are signed in with (its email must match the invitation)."""
    try:
        joined = svc.accept(db, user, data.token)
    except svc.TeamError as exc:
        raise _http(exc)
    _joined(db, joined, user, request)
    return JoinedOut(organization_id=joined.organization_id)


@router.post("/invite/register", response_model=JoinedOut, status_code=status.HTTP_201_CREATED)
def register(data: InviteRegisterIn, db: DbSession, request: Request) -> JoinedOut:
    """Create an account from the invitation and join; returns a login token."""
    try:
        user, joined = svc.register_and_accept(db, data.token, data.full_name, data.password)
    except svc.TeamError as exc:
        raise _http(exc)
    _joined(db, joined, user, request)
    token, expires_in = create_access_token(user.id)
    return JoinedOut(organization_id=joined.organization_id, access_token=token, expires_in=expires_in)
