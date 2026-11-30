"""Shared plugin errors. Every failure surfaces a Chinese reason string
so the UI can show it verbatim instead of inventing one."""
from __future__ import annotations


class PluginError(Exception):
    """A plugin call failed for a stated reason (Chinese message).

    ``status`` is the upstream HTTP status when one was seen (401 /
    403 / 429 / ...), else None: routers map it to the response status
    instead of pressing every upstream failure into a 502."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status


def plugin_http_status(exc: "PluginError") -> int:
    """Response status for a PluginError: upstream 401 (Key 无效) and
    429 (限流) pass through, everything else — including 403 — is a
    502 with a Chinese reason."""
    status = getattr(exc, "status", None)
    if status in (401, 429):
        return status
    return 502


def plugin_error_detail(exc: "PluginError", *, key_hint: str) -> str:
    """Chinese detail for a PluginError, by upstream status: 401 says
    the Key is invalid and points at the plugin page; 429 says to
    retry later; anything else keeps the plugin's own Chinese reason."""
    status = getattr(exc, "status", None)
    if status == 401:
        return f"上游 Key 无效（401），请到插件页重新填写。{key_hint}"
    if status == 429:
        return "上游限流（429），请稍后重试。"
    return str(exc)


class PluginNotConnectedError(PluginError):
    """The plugin is not connected: a required credential or config is
    missing. The plugin must never pretend it works in this state."""
