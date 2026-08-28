"""Pytest test fixtures and configuration."""

import pytest
from fastapi.testclient import TestClient

from mj.main import app


@pytest.fixture
def client() -> TestClient:
    """Provide a TestClient instance for API tests."""
    return TestClient(app)
