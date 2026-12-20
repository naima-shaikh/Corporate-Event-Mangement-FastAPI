"""Pydantic v2 schemas for request validation and response serialization."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# --- Authentication Schemas ---


class UserCreate(BaseModel):
    """Payload for registering a new user account."""

    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def strip_and_validate_name(cls, value: str) -> str:
        """Ensure full_name is not blank whitespace."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty or whitespace.")
        return cleaned


class UserResponse(BaseModel):
    """Public user response schema (never exposes hashed_password)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    created_at: datetime


class TokenResponse(BaseModel):
    """JWT bearer token response returned upon login."""

    access_token: str
    token_type: str = "bearer"


# --- Event Schemas ---


class EventBase(BaseModel):
    """Shared fields and validation rules for creating and updating events."""

    title: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    location: str = Field(..., min_length=1, max_length=200)
    event_date: date
    max_capacity: int = Field(..., gt=0, description="Maximum attendees (must be > 0)")

    @field_validator("title", "location")
    @classmethod
    def non_empty_trimmed_string(cls, value: str, info) -> str:
        """Reject strings that are empty or contain only whitespace."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} cannot be empty.")
        return cleaned


class EventCreate(EventBase):
    """Request schema for creating a new event."""


class EventUpdate(EventBase):
    """Request schema for replacing/updating an existing event via PUT."""


class EventResponse(EventBase):
    """Response schema for an event, including current registration count."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_by_id: int | None = None
    created_at: datetime
    registered_count: int = 0


# --- Registration Schemas ---


class RegistrationCreate(BaseModel):
    """Request schema for registering an employee for an event."""

    employee_name: str = Field(..., min_length=1, max_length=150)
    employee_email: EmailStr
    department: str | None = Field(default=None, max_length=100)

    @field_validator("employee_name")
    @classmethod
    def validate_employee_name(cls, value: str) -> str:
        """Ensure employee_name is not blank whitespace."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Employee name cannot be empty.")
        return cleaned

    @field_validator("employee_email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        """Normalize email casing for consistent duplicate checks."""
        return str(value).strip().lower()


class RegistrationResponse(BaseModel):
    """Response schema for an event registration record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    event_id: int
    employee_name: str
    employee_email: EmailStr
    department: str | None = None
    registered_at: datetime