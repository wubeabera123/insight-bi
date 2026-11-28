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


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: Role


class MeResponse(BaseModel):
    user: UserOut
    organizations: list[OrganizationOut]
