"""Comprehensive unit test suite for Phase 2.3 Controlled Application Launch."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from mj.domain.enums import VerificationStatus
from mj.execution.models import ExecutionContext
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.applications.errors import (
    ApplicationErrorCode,
    ApplicationPathNotFoundError,
    ApplicationTargetInvalidError,
    ApplicationVerificationFailedError,
)
from mj.tools.system.applications.launcher import ApplicationLauncher
from mj.tools.system.applications.models import (
    ApplicationRecord,
    OpenApplicationArgs,
)
from mj.tools.system.applications.resolver import ApplicationResolver
from mj.tools.system.applications.validator import LaunchTargetValidator
from mj.tools.system.applications.verifier import ApplicationLaunchVerifier
from mj.tools.system.open_app import OpenApplicationTool
from mj.verification.models import VerificationResult


@pytest.fixture
def test_catalog() -> list[ApplicationRecord]:
    """Provide a deterministic catalog of application records for tests."""
    return [
        ApplicationRecord(
            application_id="app-notepad",
            display_name="Notepad",
            executable_name="notepad.exe",
            executable_path=r"C:\Windows\System32\notepad.exe",
            aliases=["notepad", "text editor", "note pad"],
        ),
        ApplicationRecord(
            application_id="app-calc",
            display_name="Calculator",
            executable_name="calc.exe",
            executable_path=r"C:\Windows\System32\calc.exe",
            aliases=["calculator", "calc"],
        ),
        ApplicationRecord(
            application_id="app-vscode",
            display_name="Visual Studio Code",
            executable_name="code.exe",
            executable_path=r"C:\Program Files\Microsoft VS Code\Code.exe",
            aliases=["vscode", "vs code", "code"],
        ),
        ApplicationRecord(
            application_id="app-chrome",
            display_name="Google Chrome",
            executable_name="chrome.exe",
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            aliases=["chrome", "google chrome", "browser"],
        ),
        ApplicationRecord(
            application_id="app-chrome-canary",
            display_name="Google Chrome Canary",
            executable_name="chrome_canary.exe",
            executable_path=r"C:\Program Files\Google\Chrome Canary\Application\chrome.exe",
            aliases=["chrome canary"],
        ),
    ]


@pytest.fixture
def mock_discovery(test_catalog: list[ApplicationRecord]) -> ApplicationDiscoveryService:
    """Discovery service seeded with mock catalog."""
    service = ApplicationDiscoveryService()
    service._cached_catalog = test_catalog
    service._last_scan_time = 9999999999.0
    return service


# ==========================================
# 1. Target Resolution Tests
# ==========================================


def test_resolver_exact_display_name_match(mock_discovery: ApplicationDiscoveryService):
    """Exact application display name matches with high confidence."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(query="Notepad")

    assert res.resolved is True
    assert res.record is not None
    assert res.record.application_id == "app-notepad"
    assert res.record.executable_name == "notepad.exe"


def test_resolver_exact_executable_match(mock_discovery: ApplicationDiscoveryService):
    """Exact executable name query matches target record."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(query="calc.exe")

    assert res.resolved is True
    assert res.record is not None
    assert res.record.application_id == "app-calc"


def test_resolver_normalized_name_match(mock_discovery: ApplicationDiscoveryService):
    """Normalized query without spaces ('vscode') matches 'Visual Studio Code' via alias."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(query="vscode")

    assert res.resolved is True
    assert res.record is not None
    assert res.record.application_id == "app-vscode"


def test_resolver_no_match(mock_discovery: ApplicationDiscoveryService):
    """Unmatched application query returns resolved=False with APPLICATION_NOT_FOUND."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(query="RandomAppXYZ12345")

    assert res.resolved is False
    assert res.error_code == ApplicationErrorCode.APPLICATION_NOT_FOUND
    assert "not found" in res.message.lower()


def test_resolver_ambiguous_query_detection():
    """Ambiguous query with multiple close matches triggers is_ambiguous=True."""
    ambig_catalog = [
        ApplicationRecord(
            application_id="app-media-player-1",
            display_name="Media Player Classic",
            executable_name="mpc.exe",
            executable_path=r"C:\Program Files\MPC\mpc.exe",
        ),
        ApplicationRecord(
            application_id="app-media-player-2",
            display_name="Windows Media Player",
            executable_name="wmplayer.exe",
            executable_path=r"C:\Program Files\WMP\wmplayer.exe",
        ),
    ]
    service = ApplicationDiscoveryService()
    service._cached_catalog = ambig_catalog
    service._last_scan_time = 9999999999.0

    resolver = ApplicationResolver(discovery_service=service)
    res = resolver.resolve(query="Media Player")

    assert res.resolved is False
    assert res.is_ambiguous is True
    assert res.error_code == ApplicationErrorCode.APPLICATION_AMBIGUOUS


def test_resolver_explicit_application_id_success(mock_discovery: ApplicationDiscoveryService):
    """Valid explicit application_id resolves immediately."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(application_id="app-notepad")

    assert res.resolved is True
    assert res.record is not None
    assert res.record.application_id == "app-notepad"


def test_resolver_invalid_application_id_failure(mock_discovery: ApplicationDiscoveryService):
    """Invalid application_id returns APPLICATION_NOT_FOUND."""
    resolver = ApplicationResolver(discovery_service=mock_discovery)
    res = resolver.resolve(application_id="app-non-existent-999")

    assert res.resolved is False
    assert res.error_code == ApplicationErrorCode.APPLICATION_NOT_FOUND


# ==========================================
# 2. Target Validation Tests
# ==========================================


def test_validator_rejects_empty_executable_path():
    """Validator rejects application records with empty executable paths."""
    validator = LaunchTargetValidator()
    record = ApplicationRecord.model_construct(
        application_id="app-bad",
        display_name="Bad App",
        executable_name="bad.exe",
        executable_path="",
    )
    with pytest.raises(ApplicationTargetInvalidError) as exc_info:
        validator.validate(record)
    assert "empty executable_path" in str(exc_info.value)


def test_validator_rejects_forbidden_injection_characters():
    """Validator detects and blocks command injection characters in executable paths."""
    validator = LaunchTargetValidator()
    injection_records = [
        ApplicationRecord(
            application_id="app-1",
            display_name="Injected 1",
            executable_name="cmd.exe",
            executable_path="notepad.exe & whoami",
        ),
        ApplicationRecord(
            application_id="app-2",
            display_name="Injected 2",
            executable_name="cmd.exe",
            executable_path="notepad.exe; powershell",
        ),
        ApplicationRecord(
            application_id="app-3",
            display_name="Injected 3",
            executable_name="cmd.exe",
            executable_path="notepad.exe | calc",
        ),
    ]
    for r in injection_records:
        with pytest.raises(ApplicationTargetInvalidError) as exc_info:
            validator.validate(r)
        assert "forbidden character" in str(exc_info.value)


def test_validator_rejects_non_existent_file():
    """Validator raises ApplicationPathNotFoundError when executable does not exist."""
    validator = LaunchTargetValidator()
    record = ApplicationRecord(
        application_id="app-ghost",
        display_name="Ghost App",
        executable_name="ghost.exe",
        executable_path=r"C:\TotallyFakeFolder9999\ghost.exe",
    )
    with pytest.raises(ApplicationPathNotFoundError) as exc_info:
        validator.validate(record)
    assert "does not exist" in str(exc_info.value)


# ==========================================
# 3. Controlled Launch & Verifier Tests
# ==========================================


class MockAlwaysAliveVerifier(ApplicationLaunchVerifier):
    async def verify_launch(
        self, record: ApplicationRecord, pid: int | None, launch_timestamp: float
    ) -> VerificationResult:
        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verified=True,
            evidence=f"Mock verified active process PID {pid}",
            expected=f"Running process {record.executable_name}",
            actual=f"Active process PID {pid}",
        )


class MockAlwaysFailingVerifier(ApplicationLaunchVerifier):
    async def verify_launch(
        self, record: ApplicationRecord, pid: int | None, launch_timestamp: float
    ) -> VerificationResult:
        return VerificationResult(
            status=VerificationStatus.FAILED,
            verified=False,
            evidence="Mock process not found after launch",
            expected=f"Running process {record.executable_name}",
            actual="Process not detected",
            error="Process not detected",
        )


@pytest.mark.asyncio
async def test_launcher_successful_launch(mock_discovery: ApplicationDiscoveryService, tmp_path: Path):
    """Launcher coordinates discovery, validation, mock execution, and verification to COMPLETED."""
    fake_exe = tmp_path / "notepad.exe"
    fake_exe.write_text("mock binary content")

    catalog = [
        ApplicationRecord(
            application_id="app-notepad",
            display_name="Notepad",
            executable_name="notepad.exe",
            executable_path=str(fake_exe),
        )
    ]
    disc = ApplicationDiscoveryService()
    disc._cached_catalog = catalog
    disc._last_scan_time = 9999999999.0

    fake_adapter = FakeSystemAdapter()
    launcher = ApplicationLauncher(
        adapter=fake_adapter,
        discovery_service=disc,
        verifier=MockAlwaysAliveVerifier(),
    )

    result = await launcher.launch(query="Notepad")
    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.data["display_name"] == "Notepad"
    assert result.data["pid"] == 9999
    assert result.verification_status == "VERIFIED"


@pytest.mark.asyncio
async def test_launcher_verification_failure_caught(mock_discovery: ApplicationDiscoveryService, tmp_path: Path):
    """When verification fails (e.g. process terminates immediately), launcher raises error."""
    fake_exe = tmp_path / "failing_app.exe"
    fake_exe.write_text("mock binary")

    catalog = [
        ApplicationRecord(
            application_id="app-crash",
            display_name="Crash App",
            executable_name="crash.exe",
            executable_path=str(fake_exe),
        )
    ]
    disc = ApplicationDiscoveryService()
    disc._cached_catalog = catalog
    disc._last_scan_time = 9999999999.0

    fake_adapter = FakeSystemAdapter()
    launcher = ApplicationLauncher(
        adapter=fake_adapter,
        discovery_service=disc,
        verifier=MockAlwaysFailingVerifier(),
        max_retries=1,
    )

    with pytest.raises(ApplicationVerificationFailedError) as exc_info:
        await launcher.launch(query="Crash App")
    assert "Verification failed" in str(exc_info.value)


@pytest.mark.asyncio
async def test_launcher_dry_run_validation(mock_discovery: ApplicationDiscoveryService, tmp_path: Path):
    """Dry run returns validated intent without executing the binary."""
    fake_exe = tmp_path / "notepad.exe"
    fake_exe.write_text("mock binary")

    catalog = [
        ApplicationRecord(
            application_id="app-notepad",
            display_name="Notepad",
            executable_name="notepad.exe",
            executable_path=str(fake_exe),
        )
    ]
    disc = ApplicationDiscoveryService()
    disc._cached_catalog = catalog
    disc._last_scan_time = 9999999999.0

    launcher = ApplicationLauncher(discovery_service=disc)
    res = await launcher.launch(query="Notepad", dry_run=True)

    assert res.success is True
    assert res.data["dry_run"] is True
    assert res.data["application_id"] == "app-notepad"


# ==========================================
# 4. Security & Prompt Injection Tests
# ==========================================


def test_input_schema_rejects_command_separators():
    """OpenApplicationArgs rejects malicious queries containing command separators."""
    malicious_inputs = [
        {"query": "notepad & calc.exe"},
        {"query": "notepad; powershell -c evil"},
        {"query": "notepad | whoami"},
        {"query": "notepad `rmdir`"},
    ]
    for inp in malicious_inputs:
        with pytest.raises(ValidationError):
            OpenApplicationArgs.model_validate(inp)


def test_input_schema_accepts_valid_queries_and_aliases():
    """OpenApplicationArgs accepts query, application_id, or legacy application parameters."""
    v1 = OpenApplicationArgs.model_validate({"query": "Notepad"})
    assert v1.query == "Notepad"

    v2 = OpenApplicationArgs.model_validate({"application_id": "app-calc"})
    assert v2.application_id == "app-calc"

    v3 = OpenApplicationArgs.model_validate({"application": "Calculator"})
    assert v3.query == "Calculator"

    # Verified live: Gemini Live's function-calling guesses this exact key when asked to
    # open an application, despite it never being named in the tool's description.
    v4 = OpenApplicationArgs.model_validate({"application_name": "Notepad"})
    assert v4.query == "Notepad"


# ==========================================
# 5. OpenApplicationTool Integration Tests
# ==========================================


@pytest.mark.asyncio
async def test_open_application_tool_execution(tmp_path: Path):
    """OpenApplicationTool executes through launcher and returns backwards-compatible schema."""
    fake_exe = tmp_path / "calc.exe"
    fake_exe.write_text("binary")

    catalog = [
        ApplicationRecord(
            application_id="app-calc",
            display_name="Calculator",
            executable_name="calc.exe",
            executable_path=str(fake_exe),
        )
    ]
    disc = ApplicationDiscoveryService()
    disc._cached_catalog = catalog
    disc._last_scan_time = 9999999999.0

    fake_adapter = FakeSystemAdapter()
    launcher = ApplicationLauncher(
        adapter=fake_adapter,
        discovery_service=disc,
        verifier=MockAlwaysAliveVerifier(),
    )
    tool = OpenApplicationTool(launcher=launcher)
    ctx = ExecutionContext(task_id="t_app_test")

    res = await tool.execute(ctx, {"query": "Calculator"})
    assert res["started"] is True
    assert res["application"] == "Calculator"
    assert res["executable"] == "calc.exe"
    assert res["pid"] == 9999
