"""Registry for integration adapters with license feature-flag gating."""
from __future__ import annotations

import logging
from typing import Any

from tikauto.integrations.base import BaseIntegrationAdapter

logger = logging.getLogger(__name__)

# Master internal registry mapping kind -> adapter instance
_REGISTRY: dict[str, BaseIntegrationAdapter] = {}


def _ensure_defaults_registered() -> None:
    """Lazy register default built-in adapters to avoid circular import cycles."""
    if "account_health" not in _REGISTRY:
        from tikauto.integrations.account_health import AccountHealthAdapter
        register_adapter(AccountHealthAdapter())
    if "account_warming" not in _REGISTRY:
        from tikauto.integrations.account_warming import AccountWarmingAdapter
        register_adapter(AccountWarmingAdapter())
    if "data_crawler" not in _REGISTRY:
        from tikauto.integrations.data_crawler import DataCrawlerAdapter
        register_adapter(DataCrawlerAdapter())
    if "campaign_sender" not in _REGISTRY:
        from tikauto.integrations.campaign_sender import CampaignSenderAdapter
        register_adapter(CampaignSenderAdapter())


def register_adapter(adapter: BaseIntegrationAdapter) -> None:
    """Register a new task integration adapter."""
    if not adapter.kind:
        raise ValueError("Adapter must specify a non-empty 'kind' identifier.")
    _REGISTRY[adapter.kind] = adapter
    logger.debug("Registered integration adapter: %s (%s)", adapter.kind, adapter.display_name)


def get_adapter(kind: str) -> BaseIntegrationAdapter | None:
    """Look up an adapter by its unique kind identifier."""
    _ensure_defaults_registered()
    return _REGISTRY.get(kind)


def list_all_adapters() -> list[BaseIntegrationAdapter]:
    """Return all registered integration adapters."""
    _ensure_defaults_registered()
    return list(_REGISTRY.values())


def get_available_adapters(feature_flags: dict[str, Any] | None = None) -> list[BaseIntegrationAdapter]:
    """
    Filter registered adapters against the entitlements feature flags returned by the license server.
    An adapter is available if:
      - required_feature_flag is None (core feature), OR
      - feature_flags dict contains required_feature_flag set to True, OR
      - fallback compatibility for related feature flags (e.g. content_posting enables warming).
    """
    _ensure_defaults_registered()
    flags = feature_flags or {}
    available: list[BaseIntegrationAdapter] = []

    for adapter in _REGISTRY.values():
        req = adapter.required_feature_flag
        if req is None or flags.get(req) is True:
            available.append(adapter)
        elif req == "account_warming" and flags.get("content_posting") is True:
            available.append(adapter)
        elif req in ("data_crawler", "campaign_sender") and (
            flags.get("account_warming") is True or flags.get("content_posting") is True
        ):
            available.append(adapter)

    return available
