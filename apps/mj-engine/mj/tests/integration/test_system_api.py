"""Integration tests for System Tool Foundation API endpoint (GET /system/status)."""

import pytest
from fastapi.testclient import TestClient

from mj.main import create_app
from mj.tools.system.models import SystemStatusState


@pytest.fixture
def client() -> TestClient:
    """Provide a TestClient instance for API integration testing."""
    app = create_app()
    token = app.state.token_manager.token
    return TestClient(app, headers={"X-MJ-Token": token})


def test_get_system_status_endpoint(client: TestClient):
    """GET /system/status returns HTTP 200 with structured platform and capability data."""
    response = client.get("/system/status")
    assert response.status_code == 200

    data = response.json()
    assert "platform" in data
    assert data["platform"] == "windows"
    assert "adapter" in data
    assert data["adapter"] == "WindowsAdapter"
    assert "status" in data
    assert data["status"] in {SystemStatusState.READY.value, SystemStatusState.DEGRADED.value}
    assert "dependencies" in data
    assert "psutil" in data["dependencies"]
    assert "pywin32" in data["dependencies"]
    assert "pyautogui" in data["dependencies"]
    assert "capabilities" in data
    assert "applications" in data["capabilities"]
    assert "filesystem" in data["capabilities"]
    assert "audio" in data["capabilities"]
    assert "display" in data["capabilities"]
    assert "timestamp" in data


def test_root_index_includes_system_status_url(client: TestClient):
    """GET / index route lists the system status URL."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data.get("system_status_url") == "/system/status"


def test_get_system_files_search_endpoint(client: TestClient):
    """GET /system/files/search returns HTTP 200 with structured search results."""
    response = client.get("/system/files/search?q=report&scope=Downloads&limit=10")
    assert response.status_code == 200
    data = response.json()
    assert "query" in data
    assert "scope" in data
    assert "results" in data
    assert isinstance(data["results"], list)
    assert "total_matches" in data


def test_get_system_files_search_invalid_query(client: TestClient):
    """GET /system/files/search with empty query returns HTTP 422 or 400."""
    response = client.get("/system/files/search?q=")
    assert response.status_code in {400, 422}


def test_get_system_volume_endpoint(client: TestClient):
    """GET /system/audio/volume returns HTTP 200 with volume and mute state."""
    response = client.get("/system/audio/volume")
    assert response.status_code in {200, 503}
    if response.status_code == 200:
        data = response.json()
        assert "volume" in data
        assert "muted" in data
        assert 0 <= data["volume"] <= 100


def test_post_system_volume_endpoint(client: TestClient):
    """POST /system/audio/volume executes volume action."""
    response = client.post("/system/audio/volume", json={"action": "get"})
    assert response.status_code in {200, 503}
    if response.status_code == 200:
        data = response.json()
        assert "volume" in data
        assert "muted" in data
        assert data["action"] == "get"


def test_post_system_volume_invalid_value(client: TestClient):
    """POST /system/audio/volume with value > 100 returns HTTP 400 or 422."""
    response = client.post("/system/audio/volume", json={"action": "set", "value": 150})
    assert response.status_code in {400, 422}


def test_get_system_brightness_endpoint(client: TestClient):
    """GET /system/display/brightness returns HTTP 200 with brightness and support state."""
    response = client.get("/system/display/brightness")
    assert response.status_code in {200, 503}
    if response.status_code == 200:
        data = response.json()
        assert "supported" in data
        if data["supported"]:
            assert "brightness" in data


def test_post_system_brightness_endpoint(client: TestClient):
    """POST /system/display/brightness executes brightness action."""
    response = client.post("/system/display/brightness", json={"action": "get"})
    assert response.status_code in {200, 503}
    if response.status_code == 200:
        data = response.json()
        assert "action" in data
        assert data["action"] == "get"


def test_post_system_brightness_invalid_value(client: TestClient):
    """POST /system/display/brightness with value > 100 returns HTTP 400 or 422."""
    response = client.post("/system/display/brightness", json={"action": "set", "value": 150})
    assert response.status_code in {400, 422}


def test_get_system_processes_endpoint(client: TestClient):
    """GET /system/processes returns HTTP 200 with process records."""
    response = client.get("/system/processes?action=list&limit=10")
    assert response.status_code == 200
    data = response.json()
    assert "action" in data
    assert data["action"] == "list"
    assert "results" in data
    assert isinstance(data["results"], list)
    assert data["total_processes"] >= 0


def test_get_system_processes_top_cpu(client: TestClient):
    """GET /system/processes with top_cpu returns ranked results."""
    response = client.get("/system/processes?action=top_cpu&limit=5")
    assert response.status_code == 200
    data = response.json()
    assert data["action"] == "top_cpu"
    assert len(data["results"]) <= 5


def test_get_system_overview_endpoint(client: TestClient):
    """GET /system/overview returns HTTP 200 with resource summary and health."""
    response = client.get("/system/overview")
    assert response.status_code == 200
    data = response.json()
    assert "cpu_percent" in data
    assert 0 <= data["cpu_percent"] <= 100
    assert "memory_percent" in data
    assert 0 <= data["memory_percent"] <= 100
    assert "process_count" in data
    assert data["process_count"] >= 0
    assert "health_status" in data
    assert data["health_status"] in {"HEALTHY", "MODERATE_LOAD", "HIGH_LOAD", "CRITICAL_LOAD", "UNKNOWN"}
    assert "top_cpu_processes" in data
    assert "top_memory_processes" in data
    assert "verified" in data
    assert data["verified"] is True


def test_get_system_windows_endpoint(client: TestClient):
    """GET /system/windows returns list of active desktop windows."""
    response = client.get("/system/windows")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)


def test_get_system_windows_active_endpoint(client: TestClient):
    """GET /system/windows/active returns active foreground window or null."""
    response = client.get("/system/windows/active")
    assert response.status_code == 200
    data = response.json()
    if data is not None:
        assert "hwnd" in data or "handle" in data
        assert "title" in data


def test_post_system_windows_control_endpoint(client: TestClient):
    """POST /system/windows/control with list action returns success."""
    response = client.post("/system/windows/control", json={"action": "list"})
    assert response.status_code == 200
    data = response.json()
    assert data["action"] == "list"
    assert data["status"] == "COMPLETED"
    assert data["verified"] is True


def test_post_system_files_operations_dry_run(client: TestClient, tmp_path):
    """POST /system/files/operations in dry_run mode validates without disk mutation."""
    src = tmp_path / "api_test.txt"
    src.write_text("Hello API", encoding="utf-8")
    dst = tmp_path / "api_renamed.txt"

    response = client.post(
        "/system/files/operations",
        json={
            "operation": "rename",
            "source": str(src),
            "destination": str(dst),
            "dry_run": True,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["operation"] == "rename"
    assert data["status"] == "DRY_RUN"
    assert data["verified"] is True
    assert src.exists()
    assert not dst.exists()


def test_post_system_files_operations_real_rename(client: TestClient, tmp_path):
    """POST /system/files/operations performs real rename on disk."""
    src = tmp_path / "api_real_src.txt"
    src.write_text("Real API Content", encoding="utf-8")
    dst = tmp_path / "api_real_dst.txt"

    response = client.post(
        "/system/files/operations",
        json={
            "operation": "rename",
            "source": str(src),
            "destination": str(dst),
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["operation"] == "rename"
    assert data["status"] == "COMPLETED"
    assert data["verified"] is True
    assert not src.exists()
    assert dst.exists()


def test_post_system_files_operations_invalid_input(client: TestClient):
    """POST /system/files/operations returns HTTP 400 on nonexistent source."""
    response = client.post(
        "/system/files/operations",
        json={
            "operation": "rename",
            "source": "C:/nonexistent_ghost_file_12345.xyz",
            "destination": "dst.txt",
        },
    )
    assert response.status_code in {400, 422}


