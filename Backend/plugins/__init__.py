"""Plugin package: data-driven registry + one adapter module per plugin.

The catalogue lives in registry.json (data, not code). Adapters contain
only call logic — no API key is ever hard-coded here, in any adapter, or
in any test. Keys come from environment variables (see each adapter's
``key_env_var``) or from a key the user pastes into the plugin settings
UI, which the API stores only in process memory and never echoes back.
"""
