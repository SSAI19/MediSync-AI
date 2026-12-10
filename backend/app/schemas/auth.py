"""Pydantic schemas for authentication and user profiles."""

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=150)
    password: str = Field(..., min_length=4, max_length=128)


class UserProfile(BaseModel):
    id: int
    full_name: str
    email: str
    role: str
    facility_id: int | None = None
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfile
