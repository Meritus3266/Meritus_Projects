import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.deps import get_supabase
from app.factory import create_app
from tests.fakes import FakeSupabase


@pytest.fixture
def settings():
    return Settings(
        _env_file=None,
        supabase_url="http://supabase.test",
        supabase_anon_key="anon-key",
        supabase_service_role_key="service-key",
    )


@pytest.fixture
def fake():
    return FakeSupabase()


@pytest.fixture
def client(settings, fake):
    app = create_app(settings)
    app.dependency_overrides[get_supabase] = lambda: fake
    with TestClient(app) as test_client:
        yield test_client


def auth(token):
    return {"Authorization": f"Bearer {token}"}
