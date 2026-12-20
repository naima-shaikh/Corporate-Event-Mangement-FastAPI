"""FastAPI application entry point and REST endpoints for Acme Corp Event Management."""

from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import Depends, FastAPI, Query, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

import services
from auth import create_access_token, get_current_user
from db import Base, engine, get_db
from models import User
from schemas import (
    EventCreate,
    EventResponse,
    EventUpdate,
    RegistrationCreate,
    RegistrationResponse,
    TokenResponse,
    UserCreate,
    UserResponse,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database tables on startup and dispose engine on shutdown."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


app = FastAPI(
    title="Acme Corp Corporate Event Management API",
    description=(
        "REST API for managing Acme Corp internal events (product launches, workshops, "
        "team-building, corporate conferences) and employee event registrations."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


# --- Health Check ---


@app.get("/", tags=["System"])
async def root() -> dict[str, str]:
    """Verify that the API is running."""
    return {"message": "Acme Corp Corporate Event Management API is running."}


# --- Authentication Endpoints (Bonus: JWT Auth) ---


@app.post(
    "/auth/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Authentication"],
)
async def register_user(
    user_in: UserCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """Create a new user account for event management."""
    return await services.create_user(db, user_in)


@app.post(
    "/auth/login",
    response_model=TokenResponse,
    tags=["Authentication"],
)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """Authenticate with email (as username) and password to receive a JWT bearer token."""
    user = await services.authenticate_user(db, form_data.username, form_data.password)
    if user is None:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(data={"sub": str(user.id), "email": user.email})
    return TokenResponse(access_token=access_token, token_type="bearer")


# --- Event Endpoints (CRUD + Search/Filter + Pagination) ---


@app.post(
    "/events",
    response_model=EventResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Events"],
)
async def create_event(
    event_in: EventCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    """Create a new event (requires JWT authentication)."""
    return await services.create_event(db, event_in, creator_id=current_user.id)


@app.get(
    "/events",
    response_model=list[EventResponse],
    tags=["Events"],
)
async def list_events(
    db: Annotated[AsyncSession, Depends(get_db)],
    skip: Annotated[int, Query(ge=0, description="Number of records to skip")] = 0,
    limit: Annotated[
        int,
        Query(ge=1, le=100, description="Maximum number of records to return"),
    ] = 10,
    title: Annotated[
        str | None,
        Query(description="Case-insensitive partial match on event title"),
    ] = None,
    event_date: Annotated[
        date | None,
        Query(alias="date", description="Filter events by exact date (YYYY-MM-DD)"),
    ] = None,
) -> list[dict]:
    """Retrieve events publicly, with optional title/date filtering and pagination."""
    return await services.list_events(
        db,
        skip=skip,
        limit=limit,
        title=title,
        event_date=event_date,
    )


@app.get(
    "/events/{event_id}",
    response_model=EventResponse,
    tags=["Events"],
)
async def get_event(
    event_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Retrieve a specific event by ID."""
    return await services.get_event_by_id(db, event_id)


@app.put(
    "/events/{event_id}",
    response_model=EventResponse,
    tags=["Events"],
)
async def update_event(
    event_id: int,
    event_in: EventUpdate,
    db: Annotated[AsyncSession, Depends(get_db)],
    _current_user: Annotated[User, Depends(get_current_user)],
) -> dict:
    """Update an existing event by ID (requires JWT authentication)."""
    return await services.update_event(db, event_id, event_in)


@app.delete(
    "/events/{event_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Events"],
)
async def delete_event(
    event_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    _current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    """Delete an event by ID (requires JWT authentication)."""
    await services.delete_event(db, event_id)


# --- Registration Endpoints ---


@app.post(
    "/events/{event_id}/registrations",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Registrations"],
)
async def register_for_event(
    event_id: int,
    registration_in: RegistrationCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> object:
    """Register an employee for a specific event."""
    return await services.register_for_event(db, event_id, registration_in)


@app.get(
    "/events/{event_id}/registrations",
    response_model=list[RegistrationResponse],
    tags=["Registrations"],
)
async def list_event_registrations(
    event_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list:
    """View all employee registrations for a specific event."""
    return await services.list_event_registrations(db, event_id)


@app.delete(
    "/registrations/{registration_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Registrations"],
)
async def cancel_registration(
    registration_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Cancel an existing event registration by ID."""
    await services.cancel_registration(db, registration_id)