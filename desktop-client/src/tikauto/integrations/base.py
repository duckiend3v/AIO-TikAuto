"""Abstract base class and contract for all integration task adapters."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from tikauto.core.workers.context import JobContext

logger = logging.getLogger(__name__)

# Standard browser User-Agent string for high fidelity requests
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)


class BaseIntegrationAdapter(ABC):
    """
    Abstract blueprint for all task adapters in the integrations layer.
    Ensures consistent proxy wiring, header impersonation, cancel/pause checkpoints,
    and structured progress reporting.
    """

    kind: str = ""
    display_name: str = ""
    description: str = ""
    required_feature_flag: str | None = None
    default_timeout_seconds: float = 30.0

    @classmethod
    def build_proxy_url(cls, proxy_config: dict[str, Any] | None) -> str | None:
        """
        Construct a valid proxy URL (HTTP or SOCKS5) from JobContext proxy configuration.
        Format: scheme://[user:pass@]host:port
        """
        if not proxy_config:
            return None

        scheme = str(proxy_config.get("scheme", "http")).lower()
        host = str(proxy_config.get("host", "")).strip()
        port = proxy_config.get("port")
        auth = proxy_config.get("auth")

        if not host or not port:
            return None

        if auth and isinstance(auth, (tuple, list)) and len(auth) == 2:
            user, pwd = auth
            if user and pwd:
                return f"{scheme}://{user}:{pwd}@{host}:{port}"

        return f"{scheme}://{host}:{port}"

    def create_http_client(
        self,
        context: JobContext,
        timeout: float | None = None,
        custom_headers: dict[str, str] | None = None,
        follow_redirects: bool = True,
    ) -> httpx.Client:
        """
        Create a dedicated, fully configured httpx.Client instance for the account.
        Automatically injects proxy routing, realistic browser headers, and cookies.
        """
        proxy_url = self.build_proxy_url(context.proxy_config)

        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,vi;q=0.8",
            "Sec-Ch-Ua": '"Chromium";v="128", "Not;A=Brand";v="24", "Google Chrome";v="128"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1",
        }

        if custom_headers:
            headers.update(custom_headers)

        # Inject account cookies if stored in secrets
        cookie_val = context.secrets.get("cookie")
        if cookie_val:
            headers["Cookie"] = cookie_val

        timeout_sec = timeout or self.default_timeout_seconds
        client_timeout = httpx.Timeout(timeout_sec, connect=min(10.0, timeout_sec))

        return httpx.Client(
            proxy=proxy_url,
            headers=headers,
            timeout=client_timeout,
            follow_redirects=follow_redirects,
            verify=True,
        )

    @abstractmethod
    def execute(self, context: JobContext) -> None:
        """
        Execute the task business logic.
        Must periodically call context.check_point() to handle pause and cancellation,
        and context.emit_event() to report progress.
        """
        raise NotImplementedError

    def __call__(self, context: JobContext) -> None:
        """Allow adapter instance to be executed as a callable."""
        self.execute(context)
