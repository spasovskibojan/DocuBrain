import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import AfterValidator, BaseModel, EmailStr, Field, field_validator

from app.core.text import storable_text

MAX_COMPANY_NAME_LENGTH = 255

# Ana@firm.com and ana@firm.com are the same mailbox
LowercaseEmail = Annotated[EmailStr, AfterValidator(str.lower)]


class UserCreate(BaseModel):
    email: LowercaseEmail
    password: str
    company_name: Annotated[Optional[str], Field(max_length=MAX_COMPANY_NAME_LENGTH)] = None

    @field_validator("company_name")
    @classmethod
    def clean_company_name(cls, v: Optional[str]) -> Optional[str]:
        return storable_text(v) if v else v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        # bcrypt only uses the first 72 bytes
        if len(v.encode()) > 72:
            raise ValueError("Password must be at most 72 bytes long")
        return v


class LoginRequest(BaseModel):
    email: LowercaseEmail
    password: str


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    company_name: Optional[str]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
