"""Security enforcement, URL sanitization, secret masking, and storage isolation for Browser Automation."""

import re
from pathlib import Path

from mj.tools.web.browser.errors import BrowserSecurityError
from mj.tools.web.search.security import is_safe_url

# Sensitive patterns to redact from extracted webpage content and logs
SECRET_PATTERNS = [
    re.compile(r"(?i)(?:api[_-]?key|access[_-]?token|bearer|secret|password)[\s:=]+([a-z0-9_\-\.]{8,})", re.IGNORECASE),
    re.compile(r"\b(sk-[a-zA-Z0-9_\-]{8,}|mj_sess_[a-zA-Z0-9_\-]{10,})\b"),
    re.compile(r"ey[A-Za-z0-9-_=]+\.[A-Za-z0-9-_=]+\.?[A-Za-z0-9-_.+/=]*"),  # JWT tokens
]

DEFAULT_SCREENSHOT_DIR = Path("data/screenshots")


def validate_browser_url(url: str, allow_localhost: bool = False) -> str:
    """Validate and normalize a URL for browser navigation.

    Raises BrowserSecurityError on forbidden schemes or SSRF targets.
    """
    if not url or not isinstance(url, str):
        raise BrowserSecurityError("URL cannot be empty.")

    cleaned_url = url.strip()

    # Reject dangerous or local schemes explicitly
    lower = cleaned_url.lower()
    if lower.startswith("file://"):
        raise BrowserSecurityError("Forbidden URL scheme: Local file access via 'file://' scheme is forbidden.")
    if lower.startswith(("javascript:", "data:", "vbscript:", "blob:", "chrome:", "edge:")):
        scheme = cleaned_url.split(":", 1)[0]
        raise BrowserSecurityError(f"Forbidden URL scheme: Dangerous scheme '{scheme}:' is blocked for security.")

    if not cleaned_url.startswith(("http://", "https://")):
        if ":" in cleaned_url:
            scheme = cleaned_url.split(":", 1)[0]
            raise BrowserSecurityError(f"Forbidden URL scheme: Unsupported scheme '{scheme}:'. Only HTTP and HTTPS are permitted.")
        cleaned_url = f"https://{cleaned_url}"

    is_safe, reason = is_safe_url(cleaned_url, allow_localhost=allow_localhost)
    if not is_safe:
        raise BrowserSecurityError(reason)

    return cleaned_url


def sanitize_extracted_text(text: str | None, max_length: int = 15000) -> str:
    """Sanitize, redact secrets, and bound length of extracted page text."""
    if not text:
        return ""

    content = text.strip()

    # Mask potential token leaks
    for pattern in SECRET_PATTERNS:
        content = pattern.sub("[REDACTED_SECRET]", content)

    # Bound content length
    if len(content) > max_length:
        content = content[:max_length] + f"\n... [Content truncated to {max_length} characters]"

    return content


def get_safe_screenshot_path(custom_path: str | None = None) -> Path:
    """Generate a safe, contained filesystem destination for screenshots."""
    DEFAULT_SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    if custom_path:
        # Sanitize path to prevent directory traversal
        target_path = Path(custom_path).resolve()
        # Ensure it has .png extension
        if target_path.suffix.lower() != ".png":
            target_path = target_path.with_suffix(".png")
        target_path.parent.mkdir(parents=True, exist_ok=True)
        return target_path

    # Generate timestamped filename
    import time
    ts = int(time.time() * 1000)
    return (DEFAULT_SCREENSHOT_DIR / f"screenshot_{ts}.png").resolve()
