"""APNs push interface — PLACEHOLDER.

No APNs credentials exist yet and no push is sent from here. When the iOS team supplies
the APNs key (.p8) + key id + team id + bundle id, implement `send_push()` with
HTTP/2 to api.push.apple.com and store credentials in the Secure Vault / env only.
Interface (stable for the iOS client):
  - send_push(device_token, title, body, data) -> dict{ok, apns_id | error}
  - send_digest_ready(user_id, digest_id) -> routes the daily-digest notification
"""
from __future__ import annotations


class APNsNotConfigured(Exception):
    pass


def send_push(device_token: str, title: str, body: str, data: dict | None = None) -> dict:
    raise APNsNotConfigured(
        "APNs is not configured: no .p8 key / key id / team id supplied. "
        "Add them via env (APNS_KEY_ID, APNS_TEAM_ID, APNS_BUNDLE_ID, APNS_KEY_PATH) "
        "and implement HTTP/2 delivery here.")


def send_digest_ready(user_id: int, digest_id: int) -> dict:
    raise APNsNotConfigured("APNs is not configured; digest notification not sent.")
