"""Async unit and integration tests for the Acme Corp Event Management API."""

from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from db import Base, get_db
from main import app

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


@pytest_asyncio.fixture(autouse=True)
async def setup_database() -> AsyncGenerator[None, None]:
    """Create fresh tables before each test and drop them afterward."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
    """Provide a test database session."""
    async with TestSessionLocal() as session:
        yield session


app.dependency_overrides[get_db] = override_get_db


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """Provide an async HTTP test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def get_auth_headers(client: AsyncClient) -> dict[str, str]:
    """Register a test user and return Authorization Bearer headers."""
    await client.post(
        "/auth/register",
        json={
            "email": "organizer@acmecorp.com",
            "full_name": "Alex Organizer",
            "password": "StrongPassword123",
        },
    )
    login_res = await client.post(
        "/auth/login",
        data={
            "username": "organizer@acmecorp.com",
            "password": "StrongPassword123",
        },
    )
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_protected_event_creation_requires_auth(client: AsyncClient) -> None:
    """Unauthenticated requests to POST /events should return 401 Unauthorized."""
    res = await client.post(
        "/events",
        json={
            "title": "Python Workshop",
            "location": "HQ Room 101",
            "event_date": "2026-11-20",
            "max_capacity": 25,
        },
    )
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_event_crud_filtering_and_pagination(client: AsyncClient) -> None:
    """Test creating, listing, filtering, paginating, updating, and deleting events."""
    headers = await get_auth_headers(client)

    ev1 = await client.post(
        "/events",
        headers=headers,
        json={
            "title": "Python Backend Workshop",
            "description": "Hands-on FastAPI session",
            "location": "Auditorium A",
            "event_date": "2026-11-20",
            "max_capacity": 30,
        },
    )
    assert ev1.status_code == 201
    event_id = ev1.json()["id"]

    await client.post(
        "/events",
        headers=headers,
        json={
            "title": "Q4 Product Launch",
            "location": "Main Hall",
            "event_date": "2026-12-05",
            "max_capacity": 100,
        },
    )

    # Filter by title
    filtered = await client.get("/events", params={"title": "Python"})
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["title"] == "Python Backend Workshop"

    # Filter by date
    by_date = await client.get("/events", params={"date": "2026-12-05"})
    assert by_date.status_code == 200
    assert len(by_date.json()) == 1

    # Pagination
    paged = await client.get("/events", params={"skip": 0, "limit": 1})
    assert paged.status_code == 200
    assert len(paged.json()) == 1

    # Update event
    updated = await client.put(
        f"/events/{event_id}",
        headers=headers,
        json={
            "title": "Python & SQLAlchemy Workshop",
            "description": "Updated description",
            "location": "Auditorium B",
            "event_date": "2026-11-21",
            "max_capacity": 40,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["max_capacity"] == 40

    # Delete event
    deleted = await client.delete(f"/events/{event_id}", headers=headers)
    assert deleted.status_code == 204

    missing = await client.get(f"/events/{event_id}")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_validation_errors_return_422(client: AsyncClient) -> None:
    """Invalid event or registration payloads should return 422 Unprocessable Entity."""
    headers = await get_auth_headers(client)

    bad_event = await client.post(
        "/events",
        headers=headers,
        json={
            "title": "   ",
            "location": "Room 2",
            "event_date": "not-a-date",
            "max_capacity": 0,
        },
    )
    assert bad_event.status_code == 422


@pytest.mark.asyncio
async def test_registration_business_rules_and_cancellation(client: AsyncClient) -> None:
    """Test duplicate registration (409), capacity limit (409), missing event (404), and cancel."""
    headers = await get_auth_headers(client)

    # Registering for a non-existent event -> 404
    missing_ev_reg = await client.post(
        "/events/999/registrations",
        json={
            "employee_name": "Jane Doe",
            "employee_email": "jane@acmecorp.com",
            "department": "Engineering",
        },
    )
    assert missing_ev_reg.status_code == 404

    # Create event with capacity = 1
    ev = await client.post(
        "/events",
        headers=headers,
        json={
            "title": "Team Sync",
            "location": "Lounge",
            "event_date": "2026-11-25",
            "max_capacity": 1,
        },
    )
    event_id = ev.json()["id"]

    # First registration succeeds -> 201
    reg1 = await client.post(
        f"/events/{event_id}/registrations",
        json={
            "employee_name": "Jane Doe",
            "employee_email": "jane@acmecorp.com",
            "department": "Engineering",
        },
    )
    assert reg1.status_code == 201
    reg1_id = reg1.json()["id"]

    # Duplicate registration by same employee -> 409
    dup_reg = await client.post(
        f"/events/{event_id}/registrations",
        json={
            "employee_name": "Jane Doe",
            "employee_email": "jane@acmecorp.com",
            "department": "Engineering",
        },
    )
    assert dup_reg.status_code == 409

    # Second distinct employee exceeds capacity (1) -> 409
    full_reg = await client.post(
        f"/events/{event_id}/registrations",
        json={
            "employee_name": "John Smith",
            "employee_email": "john@acmecorp.com",
            "department": "Product",
        },
    )
    assert full_reg.status_code == 409

    # View registrations
    regs_list = await client.get(f"/events/{event_id}/registrations")
    assert regs_list.status_code == 200
    assert len(regs_list.json()) == 1

    # Cancel registration -> 204
    cancel_res = await client.delete(f"/registrations/{reg1_id}")
    assert cancel_res.status_code == 204

    # Now John can register because capacity freed up -> 201
    reg2 = await client.post(
        f"/events/{event_id}/registrations",
        json={
            "employee_name": "John Smith",
            "employee_email": "john@acmecorp.com",
            "department": "Product",
        },
    )
    assert reg2.status_code == 201