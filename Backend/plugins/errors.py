"""Shared plugin errors. Every failure surfaces a Chinese reason string
so the UI can show it verbatim instead of inventing one."""
from __future__ import annotations


class PluginError(Exception):
    """A plugin call failed for a stated reason (Chinese message)."""


class PluginNotConnectedError(PluginError):
    """The plugin is not connected: a required credential or config is
    missing. The plugin must never pretend it works in this state."""
