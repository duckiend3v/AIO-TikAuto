"""Browser automation package with CDP control and Show/Hide visibility."""
from tikauto.core.browser.manager import (
    BrowserManager,
    BrowserSession,
    CdpConnection,
    CdpError,
    ProxySettings,
    find_browser_executable,
)

__all__ = [
    "BrowserManager",
    "BrowserSession",
    "CdpConnection",
    "CdpError",
    "ProxySettings",
    "find_browser_executable",
]
