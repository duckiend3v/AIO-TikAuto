"""Integrations module providing pluggable task adapters."""
from tikauto.integrations.account_health import AccountHealthAdapter
from tikauto.integrations.account_warming import AccountWarmingAdapter, resolve_spin_text
from tikauto.integrations.base import BaseIntegrationAdapter
from tikauto.integrations.registry import (
    get_adapter,
    get_available_adapters,
    list_all_adapters,
    register_adapter,
)

__all__ = [
    "AccountHealthAdapter",
    "AccountWarmingAdapter",
    "BaseIntegrationAdapter",
    "get_adapter",
    "get_available_adapters",
    "list_all_adapters",
    "register_adapter",
    "resolve_spin_text",
]
