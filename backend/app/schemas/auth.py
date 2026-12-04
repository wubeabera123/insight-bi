import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.membership import Role


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    organization_name: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


class RegisterResponse(BaseModel):
    email: EmailStr
    verification_required: bool = True
    message: str


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=2048)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class MessageResponse(BaseModel):
    message: str


class GoogleSignInRequest(BaseModel):
    credential: str = Field(min_length=20, max_length=4096, description="ID token from Google's button")


class GoogleTokenResponse(TokenResponse):
    is_new_user: bool


class AuthProviders(BaseModel):
    password: bool = True
    google: bool
    google_client_id: str | None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    avatar_url: str | None = None


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: Role


class MeResponse(BaseModel):
    user: UserOut
    organizations: list[OrganizationOut]
