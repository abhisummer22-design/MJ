"""Integration tests for System Tool Foundation API endpoint (GET /system/status)."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from mj.main import create_app
from mj.tools.system.models import SystemStatusState


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """Provide a TestClient instance for API integration testing.

    Entered as a context manager, so the app's startup runs and the database schema the file-operations route
    writes to exists. That route now raises a confirmation for a destructive call, and a confirmation with no
    task behind it can be approved and then never do anything, so the task row matters as much as the
    confirmation row.
    """
    app = create_app()
    token = app.state.token_manager.token
    with TestClient(app, headers={"X-MJ-Token": token}) as entered:
        yield entered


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


def test_post_system_files_operations_holds_a_delete_for_confirmation(client: TestClient, tmp_path):
    """A delete over HTTP is held as a question, not performed.

    This route used to call the file service directly, so `{"operation": "delete"}` removed the file with
    no policy evaluation and nothing to approve - the exact request the assistant stops and asks about went
    through untouched when it arrived by HTTP instead. It now answers 202 with a confirmation to approve, and
    the file is still there until somebody does.
    """
    src = tmp_path / "must_survive.txt"
    src.write_text("still here", encoding="utf-8")

    response = client.post(
        "/system/files/operations",
        json={"operation": "delete", "source": str(src)},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "AWAITING_CONFIRMATION"
    assert body["operation"] == "delete"
    assert body["confirmation_id"]
    assert src.exists(), "the file was deleted over HTTP before anyone approved it"


@pytest.mark.parametrize("spelling", ["delete", "del", "remove", "rm", "erase", "hatao", "mitao", "khatam"])
def test_no_destructive_spelling_gets_through_this_route(client: TestClient, tmp_path, spelling: str):
    """The alias map normalises these to delete, so each one must raise a question and change nothing.

    The property under test is not the status code but the absence of the effect: no spelling of a
    destructive operation may put a file on disk's way out without a confirmation somebody approved.
    """
    src = tmp_path / f"alias_{spelling}.txt"
    src.write_text("still here", encoding="utf-8")

    response = client.post(
        "/system/files/operations",
        json={"operation": spelling, "source": str(src)},
    )

    assert response.status_code == 202, f"'{spelling}' was neither held nor refused"
    assert response.json()["confirmation_id"], f"'{spelling}' was allowed through with nothing to approve"
    assert src.exists(), f"'{spelling}' deleted the file"


def test_a_delete_dry_run_is_still_allowed(client: TestClient, tmp_path):
    """A dry run never touches disk, so checking what a delete would do must stay open."""
    src = tmp_path / "dry_run_delete.txt"
    src.write_text("still here", encoding="utf-8")

    response = client.post(
        "/system/files/operations",
        json={"operation": "delete", "source": str(src), "dry_run": True},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "DRY_RUN"
    assert src.exists()


