"""Sends transactional email (verification links) through a configurable backend.

- console: prints the email to the server log (local development, no setup)
- brevo:   Brevo's HTTPS API (free tier); works on hosts that block SMTP ports
- smtp:    any SMTP server, e.g. Gmail with an app password
"""

import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

import httpx

from app.core.config import get_settings

log = logging.getLogger("insightbi.email")


class EmailError(RuntimeError):
    pass


def send_email(to: str, subject: str, text: str, html: str) -> None:
    settings = get_settings()
    backend = settings.email_backend.lower()
    if backend == "console":
        # print() so it always shows in `docker compose logs backend`
        print(f"\n===== EMAIL (console backend) =====\nTo: {to}\nSubject: {subject}\n\n{text}\n===================================\n", flush=True)
    elif backend == "brevo":
        _send_brevo(to, subject, text, html)
    elif backend == "smtp":
        _send_smtp(to, subject, text, html)
    else:
        raise EmailError(f"Unknown EMAIL_BACKEND '{settings.email_backend}'")


def parse_sender(value: str) -> tuple[str, str]:
    """(name, address) from EMAIL_FROM. Accepts "Name <a@b.com>", "a@b.com", and the common
    slip "Name a@b.com" (no angle brackets)."""
    value = value.strip()
    name, address = parseaddr(value)
    # No brackets but spaces, e.g. "InsightBI wubeabera@gmail.com": parseaddr would glue the
    # words into one bogus address ("InsightBIwubeabera@gmail.com"), so split them ourselves.
    if "@" not in address or ("<" not in value and " " in value):
        words = value.replace("<", " ").replace(">", " ").split()
        address = next((w for w in words if "@" in w), "")
        name = " ".join(w for w in words if "@" not in w)
    if "@" not in address:
        raise EmailError(f"EMAIL_FROM has no email address: {value!r} (use 'InsightBI <you@example.com>')")
    return name or "InsightBI", address


def _sender() -> tuple[str, str]:
    return parse_sender(get_settings().email_from)


def _send_brevo(to: str, subject: str, text: str, html: str) -> None:
    settings = get_settings()
    name, address = _sender()
    try:
        response = httpx.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={"api-key": settings.brevo_api_key, "accept": "application/json"},
            json={
                "sender": {"name": name, "email": address},
                "to": [{"email": to}],
                "subject": subject,
                "textContent": text,
                "htmlContent": html,
            },
            timeout=15,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        detail = exc.response.text[:200] if isinstance(exc, httpx.HTTPStatusError) else str(exc)
        raise EmailError(f"Brevo could not send the email: {detail}") from exc


def _send_smtp(to: str, subject: str, text: str, html: str) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["From"] = formataddr(_sender())
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        raise EmailError(f"SMTP could not send the email: {exc}") from exc
