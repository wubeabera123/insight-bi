"""Verifies Google ID tokens ("Sign in with Google").

The browser gets a signed JWT from Google. We never trust its contents until
Google's library has verified:
  - the signature, using Google's current public keys
  - `aud` == our OAuth client id (token was issued for THIS app)
  - `iss` is Google, and the token is not expired
Then we additionally require a verified email address.
"""

from dataclasses import dataclass

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}

# Reused across calls: caches HTTP connections to Google's key endpoint.
_transport = google_requests.Request()


class GoogleAuthError(Exception):
    """The Google credential is invalid, expired, or unacceptable."""


@dataclass(frozen=True)
class GoogleIdentity:
    sub: str
    email: str
    full_name: str
    picture: str | None


def verify_google_credential(credential: str, client_id: str) -> GoogleIdentity:
    try:
        claims = id_token.verify_oauth2_token(credential, _transport, client_id)
    except ValueError as exc:  # bad signature, wrong audience, expired, malformed...
        raise GoogleAuthError("Invalid or expired Google sign-in") from exc

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise GoogleAuthError("Token was not issued by Google")
    if not claims.get("email") or not claims.get("email_verified"):
        raise GoogleAuthError("Your Google account email is not verified")

    email = str(claims["email"]).lower()
    return GoogleIdentity(
        sub=str(claims["sub"]),
        email=email,
        full_name=str(claims.get("name") or email.split("@")[0])[:200],
        picture=claims.get("picture"),
    )
