import asyncio
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import AccountConfig, ProviderConfig
from app.database import Base, engine
import app.models.task  # noqa: F401 - register TaskModel with Base.metadata


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield loop
    loop.close()


@pytest_asyncio.fixture(autouse=True)
async def setup_database():
    """Create all tables before each test."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(autouse=True)
async def clear_api_key():
    """Clear API key for testing."""
    from app.config import settings as s
    s.gateway.api_key = ""
    yield


@pytest_asyncio.fixture
async def app() -> FastAPI:
    from app.main import app
    return app


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def sample_account() -> AccountConfig:
    return AccountConfig(
        id="test-account",
        api_key="test-key",
        base_url="https://api.test.com/v1",
        enabled=True,
        weight=10,
    )


@pytest.fixture
def scheduler():
    from app.scheduler.engine import SchedulerEngine
    eng = SchedulerEngine()
    return eng


@pytest.fixture
def load_balancer():
    from app.scheduler.load_balancer import LoadBalancer
    lb = LoadBalancer()
    return lb
