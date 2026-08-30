"""Security and SSRF protection validators for Web Search and URLs."""

import ipaddress
from urllib.parse import urlparse

# Blocked schemes
ALLOWED_SCHEMES = {"http", "https"}

# Blocked hostnames / local names
BLOCKED_HOSTNAMES = {
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "::1",
    "metadata.google.internal",
    "instance-data",
}

# Blocked IP networks (IPv4 and IPv6)
BLOCKED_IP_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),  # Loopback
    ipaddress.ip_network("10.0.0.0/8"),  # Private Class A
    ipaddress.ip_network("172.16.0.0/12"),  # Private Class B
    ipaddress.ip_network("192.168.0.0/16"),  # Private Class C
    ipaddress.ip_network("169.254.0.0/16"),  # Link-local / Cloud metadata
    ipaddress.ip_network("0.0.0.0/8"),  # Current network
    ipaddress.ip_network("::1/128"),  # IPv6 Loopback
    ipaddress.ip_network("fc00::/7"),  # IPv6 Unique Local
    ipaddress.ip_network("fe80::/10"),  # IPv6 Link-local
]


def is_safe_url(url: str, allow_localhost: bool = False) -> tuple[bool, str]:
    """Validate a target URL against SSRF and scheme safety rules.

    Returns:
        (is_safe, failure_reason)
    """
    if not url or not isinstance(url, str):
        return False, "Empty or invalid URL."

    cleaned_url = url.strip()

    # 1. Scheme Check
    try:
        parsed = urlparse(cleaned_url)
    except Exception as err:  # noqa: BLE001
        return False, f"URL parse error: {err}"

    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        return False, f"Forbidden URL scheme '{scheme}'. Only HTTP and HTTPS are permitted."

    # 2. Hostname Check
    hostname = (parsed.hostname or "").lower().strip()
    if not hostname:
        return False, "Missing hostname in URL."

    if not allow_localhost and hostname in BLOCKED_HOSTNAMES:
        return False, f"Forbidden host '{hostname}' (loopback/internal target blocked)."

    # 3. IP address resolution and private network check
    try:
        # Check if hostname is direct IP literal
        ip = ipaddress.ip_address(hostname)
        if not allow_localhost:
            for net in BLOCKED_IP_NETWORKS:
                if ip in net:
                    return False, f"Forbidden IP address '{ip}' falls within private/internal network {net}."
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False, f"Forbidden IP address '{ip}' is a private, loopback, or reserved address."
    except ValueError:
        # Hostname is a domain name. Resolve DNS in a lightweight check if not localhost
        if not allow_localhost and hostname.endswith((".local", ".internal", ".localhost")):
            return False, f"Forbidden internal top-level domain for host '{hostname}'."

    # 4. Dangerous URI patterns (e.g. embedded credentials)
    if parsed.username or parsed.password:
        return False, "URLs with embedded username/password credentials are strictly forbidden."

    return True, "URL is valid and safe."


def extract_domain(url: str) -> str:
    """Safely extract source domain from a URL."""
    try:
        parsed = urlparse(url)
        return (parsed.hostname or parsed.netloc or "").lower()
    except Exception:  # noqa: BLE001
        return ""
