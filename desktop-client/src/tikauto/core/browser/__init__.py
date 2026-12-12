"""Browser automation package with CDP control and Show/Hide visibility."""
from tikauto.core.browser.manager import (
    BrowserManager,
    BrowserSession,
    find_browser_executable,
)

__all__ = [
    "BrowserManager",
    "BrowserSession",
    "find_browser_executable",
]
