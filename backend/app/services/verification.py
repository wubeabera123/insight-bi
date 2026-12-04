"""Email verification: send the link, and confirm the address when it is clicked."""

import html
import logging
from datetime import UTC, datetime
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.email import EmailError, send_email
from app.core.security import create_email_token, decode_email_token
from app.models import User

log = logging.getLogger("insightbi.verification")


class InvalidVerificationLink(Exception):
    """The link is malformed, expired, or no longer matches the account."""


def verification_link(user: User) -> str:
    settings = get_settings()
    token = create_email_token(user.id, user.email, settings.email_verification_hours)
    return f"{settings.frontend_url.rstrip('/')}/verify-email?{urlencode({'token': token})}"


def verification_email(user: User, link: str) -> tuple[str, str, str]:
    """Returns (subject, plain text, HTML)."""
    hours = get_settings().email_verification_hours
    name = user.full_name.split()[0] if user.full_name.strip() else "there"
    subject = "Confirm your email for InsightBI"
    text = (
        f"Hi {name},\n\n"
        f"Confirm your email address to start using InsightBI:\n{link}\n\n"
        f"The link expires in {hours} hours. If you didn't create an account, ignore this email."
    )
    safe_name, safe_link = html.escape(name), html.escape(link, quote=True)
    body = f"""<!DOCTYPE html>
<html><body style="margin:0;padding:24px;background:#f6f7f9;font-family:Arial,Helvetica,sans-serif;color:#111318">
  <table role="presentation" width="100%" style="max-width:480px;margin:0 auto;background:#ffffff;border:1px solid #e4e6eb;border-radius:12px">
    <tr><td style="padding:28px">
      <p style="margin:0 0 16px;font-size:18px;font-weight:bold">InsightBI</p>
      <p style="margin:0 0 12px">Hi {safe_name},</p>
      <p style="margin:0 0 20px">Confirm your email address to start asking questions about your data.</p>
      <p style="margin:0 0 20px">
        <a href="{safe_link}" style="display:inline-block;background:#2a78d6;color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:bold">Confirm email</a>
      </p>
      <p style="margin:0 0 8px;font-size:13px;color:#52555e">Or paste this link into your browser:<br>
        <a href="{safe_link}" style="color:#2a78d6;word-break:break-all">{safe_link}</a></p>
      <p style="margin:16px 0 0;font-size:13px;color:#868a94">The link expires in {hours} hours. If you didn't create an account, ignore this email.</p>
    </td></tr>
  </table>
</body></html>"""
    return subject, text, body


def send_verification_email(user: User) -> None:
    """Sends the link. Runs in the background: failures are logged, never shown to the user."""
    subject, text, body = verification_email(user, verification_link(user))
    try:
        send_email(user.email, subject, text, body)
    except EmailError as exc:
        log.error("Verification email to user %s failed: %s", user.id, exc)


def confirm_email(db: Session, token: str) -> User:
    decoded = decode_email_token(token)
    if decoded is None:
        raise InvalidVerificationLink("This verification link is invalid or has expired")
    user_id, email = decoded
    user = db.get(User, user_id)
    if user is None or user.email != email:
        raise InvalidVerificationLink("This verification link is no longer valid")
    if user.email_verified_at is None:  # clicking the link twice is fine
        user.email_verified_at = datetime.now(UTC)
        db.commit()
    return user


def find_unverified_password_user(db: Session, email: str) -> User | None:
    """The account a 'resend' request may email: exists, unverified, signs in with a password."""
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None or user.email_verified_at is not None or user.hashed_password is None:
        return None
    return user
