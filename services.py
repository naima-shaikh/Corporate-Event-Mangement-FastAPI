"""Business logic and asynchronous database operations for events and registrations."""

from datetime import date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth import hash_password, verify_password
from models import Event, Registration, User
from schemas import EventCreate, EventUpdate, RegistrationCreate, UserCreate


# --- User / Auth Service ---


async def create_user(db: AsyncSession, user_in: UserCreate) -> User:
    """Register a new user after checking for duplicate email."""
    existing_stmt = select(User).where(User.email == user_in.email.lower())
    existing_user = (await db.execute(existing_stmt)).scalar_one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    user = User(
        email=user_in.email.lower(),
        full_name=user_in.full_name,
        hashed_password=hash_password(user_in.password),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User | None:
    """Authenticate a user by email and password."""
    stmt = select(User).where(User.email == email.strip().lower())
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or not verify_password(password, user.hashed_password):
        return None
    return user


# --- Helper Functions ---


async def _get_registration_count(db: AsyncSession, event_id: int) -> int:
    """Return the total number of active registrations for a given event."""
    stmt = select(func.count(Registration.id)).where(Registration.event_id == event_id)
    count = (await db.execute(stmt)).scalar_one()
    return int(count)


def _serialize_event(event: Event, registered_count: int) -> dict:
    """Build an event dictionary enriched with the current registration count."""
    return {
        "id": event.id,
        "title": event.title,
        "description": event.description,
        "location": event.location,
        "event_date": event.event_date,
        "max_capacity": event.max_capacity,
        "created_by_id": event.created_by_id,
        "created_at": event.created_at,
        "registered_count": registered_count,
    }


# --- Event Service ---


async def create_event(
    db: AsyncSession,
    event_in: EventCreate,
    creator_id: int | None = None,
) -> dict:
    """Create a new event in the database."""
    event = Event(
        title=event_in.title,
        description=event_in.description,
        location=event_in.location,
        event_date=event_in.event_date,
        max_capacity=event_in.max_capacity,
        created_by_id=creator_id,
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)
    return _serialize_event(event, registered_count=0)


async def list_events(
    db: AsyncSession,
    skip: int = 0,
    limit: int = 10,
    title: str | None = None,
    event_date: date | None = None,
) -> list[dict]:
    """Retrieve events with optional title/date filtering and pagination."""
    reg_count_subq = (
        select(
            Registration.event_id,
            func.count(Registration.id).label("reg_count"),
        )
        .group_by(Registration.event_id)
        .subquery()
    )

    stmt = (
        select(
            Event,
            func.coalesce(reg_count_subq.c.reg_count, 0).label("registered_count"),
        )
        .outerjoin(reg_count_subq, Event.id == reg_count_subq.c.event_id)
    )

    if title and title.strip():
        stmt = stmt.where(Event.title.ilike(f"%{title.strip()}%"))
    if event_date is not None:
        stmt = stmt.where(Event.event_date == event_date)

    stmt = stmt.order_by(Event.event_date.asc(), Event.id.asc()).offset(skip).limit(limit)
    rows = (await db.execute(stmt)).all()

    return [
        _serialize_event(event, registered_count=int(reg_count))
        for event, reg_count in rows
    ]


async def get_event_by_id(db: AsyncSession, event_id: int) -> dict:
    """Retrieve a single event by ID or raise 404 Not Found."""
    stmt = select(Event).where(Event.id == event_id)
    event = (await db.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found.",
        )

    count = await _get_registration_count(db, event_id)
    return _serialize_event(event, registered_count=count)


async def update_event(
    db: AsyncSession,
    event_id: int,
    event_in: EventUpdate,
) -> dict:
    """Update an existing event after verifying it exists and respects capacity."""
    stmt = select(Event).where(Event.id == event_id)
    event = (await db.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found.",
        )

    current_registrations = await _get_registration_count(db, event_id)
    if event_in.max_capacity < current_registrations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Cannot set max_capacity ({event_in.max_capacity}) below current "
                f"registrations ({current_registrations})."
            ),
        )

    event.title = event_in.title
    event.description = event_in.description
    event.location = event_in.location
    event.event_date = event_in.event_date
    event.max_capacity = event_in.max_capacity

    await db.commit()
    await db.refresh(event)
    return _serialize_event(event, registered_count=current_registrations)


async def delete_event(db: AsyncSession, event_id: int) -> None:
    """Delete an event by ID or raise 404 Not Found."""
    stmt = select(Event).where(Event.id == event_id)
    event = (await db.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found.",
        )

    await db.delete(event)
    await db.commit()


# --- Registration Service ---


async def register_for_event(
    db: AsyncSession,
    event_id: int,
    registration_in: RegistrationCreate,
) -> Registration:
    """Register an employee for an event while enforcing existence, uniqueness, and capacity."""
    # Lock the event row to prevent race conditions on capacity checks
    event_stmt = select(Event).where(Event.id == event_id).with_for_update()
    event = (await db.execute(event_stmt)).scalar_one_or_none()
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found.",
        )

    # Rule 1: An employee cannot register for the same event twice
    dup_stmt = select(Registration).where(
        Registration.event_id == event_id,
        Registration.employee_email == registration_in.employee_email,
    )
    existing_reg = (await db.execute(dup_stmt)).scalar_one_or_none()
    if existing_reg is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Employee '{registration_in.employee_email}' is already registered "
                f"for event {event_id}."
            ),
        )

    # Rule 2: An event cannot accept registrations beyond its maximum capacity
    current_count = await _get_registration_count(db, event_id)
    if current_count >= event.max_capacity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Event {event_id} has reached its maximum capacity ({event.max_capacity}).",
        )

    registration = Registration(
        event_id=event_id,
        employee_name=registration_in.employee_name,
        employee_email=registration_in.employee_email,
        department=registration_in.department,
    )
    db.add(registration)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate registration detected.",
        ) from exc

    await db.refresh(registration)
    return registration


async def list_event_registrations(db: AsyncSession, event_id: int) -> list[Registration]:
    """List all registrations for an event, verifying the event exists first."""
    event_stmt = select(Event.id).where(Event.id == event_id)
    event_exists = (await db.execute(event_stmt)).scalar_one_or_none()
    if event_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event with id {event_id} not found.",
        )

    stmt = (
        select(Registration)
        .where(Registration.event_id == event_id)
        .order_by(Registration.registered_at.asc(), Registration.id.asc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def cancel_registration(db: AsyncSession, registration_id: int) -> None:
    """Cancel/delete a registration by ID or raise 404 Not Found."""
    stmt = select(Registration).where(Registration.id == registration_id)
    registration = (await db.execute(stmt)).scalar_one_or_none()
    if registration is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Registration with id {registration_id} not found.",
        )

    await db.delete(registration)
    await db.commit()