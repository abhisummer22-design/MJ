"""Manual verification script for Phase 2.18 Visual Grounding on Windows Chromium."""

import socket
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler

import pytest

from mj.tools.web.browser.grounding_engine import VisualGroundingEngine
from mj.tools.web.browser.grounding_models import GroundingRequest, GroundingStatus
from mj.tools.web.browser.models import BrowserAction, BrowserActionArgs
from mj.tools.web.browser.service import BrowserService
from mj.tools.web.browser.session import BrowserSessionManager

MANUAL_PAGE_HTML = """<!DOCTYPE html>
<html>
<head><title>Windows Manual Visual Grounding</title></head>
<body>
    <h2>Windows Grounding Test Page</h2>
    <button id="main-btn" onclick="document.body.style.backgroundColor='lightgreen'">Click Me</button>
</body>
</html>
"""


@pytest.mark.asyncio
async def test_windows_manual_grounding_click():
    """Manual test: Real Windows Chromium session visual grounding and click interaction."""
    # Start ephemeral local server
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(MANUAL_PAGE_HTML.encode("utf-8"))

        def log_message(self, format, *args):
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    manager = BrowserSessionManager()
    service = BrowserService(session_manager=manager)
    grounding = VisualGroundingEngine()
    session_id = "win_manual_ground_sess"

    try:
        await manager.start_session(session_id=session_id)
        page = await manager.get_current_page(session_id=session_id)
        await page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")

        req = GroundingRequest(query="Click Me", session_id=session_id)
        res = await grounding.ground(req, page)

        assert res.status == GroundingStatus.SUCCESS
        assert res.selected_candidate is not None

        click_res = await service.execute_action(
            BrowserActionArgs(
                action=BrowserAction.CLICK,
                session_id=session_id,
                selector="#main-btn",
            )
        )
        assert click_res.status == "COMPLETED"
        assert click_res.verified is True
    finally:
        await manager.close_all()
        server.shutdown()
        server.server_close()
