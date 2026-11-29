"""IMAP pull + forwarding接入说明 (Gmail / Outlook / QQ / 163 / 学校邮箱).

DESIGN DECISION (v1): dedicated subscription mailbox + mail forwarding.
- The user creates ONE dedicated mailbox (e.g. scholarfeed-alerts@...)
  and points every alert / TOC subscription at it, OR sets up forwarding
  rules from existing mailboxes to that address.
- This engine then reads ONLY that mailbox over IMAP. It never asks for
  OAuth / password access to the user's whole personal mailbox in v1.

WHY NOT "READ ALL OF GMAIL" FIRST:
- Full Gmail read access needs a Google Cloud OAuth client. For a
  personal (non-Workspace) account, scopes like gmail.readonly trigger
  Google's OAuth verification / "unverified app" warnings for any
  non-trivial use, and broad mailbox access is a large privacy blast
  radius. That risk is documented here deliberately; if full Gmail read
  is wanted later, it must be a separate, explicit user decision with
  its own OAuth client, restricted scopes, and a security review -- not
  silently bundled into v1.

Provider IMAP settings (standard, verify against the provider's docs --
settings change; no credentials are stored here):
    Gmail:    imap.gmail.com:993 SSL -- needs an App Password when 2FA is
              on (or OAuth); plain password login is blocked by Google.
    Outlook:  outlook.office365.com:993 SSL
    QQ:       imap.qq.com:993 SSL -- needs a QQ Mail authorization code,
              not the login password.
    163:      imap.163.com:993 SSL -- needs a 163 client authorization
              code (set at mail.163.com), not the login password.
    学校邮箱:   provider-dependent; usually imap.<school-domain>:993 or
              :143 STARTTLS -- check the school IT help page.

SECURITY: credentials are passed in by the caller (env vars / secret
store), never written to files by this module. This file contains NO
real credentials and no code path that stores them.
"""
from __future__ import annotations

import imaplib
import os
import ssl
from dataclasses import dataclass

PROVIDERS: dict[str, dict] = {
    "gmail": {
        "host": "imap.gmail.com", "port": 993, "ssl": True,
        "note": "App Password (2FA on) or OAuth; plain password blocked. "
                "Full-mailbox OAuth read is OUT OF SCOPE for v1 (see module docstring).",
    },
    "outlook": {
        "host": "outlook.office365.com", "port": 993, "ssl": True,
        "note": "Microsoft account password or app password; modern auth may be required.",
    },
    "qq": {
        "host": "imap.qq.com", "port": 993, "ssl": True,
        "note": "QQ Mail authorization code required, not the login password.",
    },
    "163": {
        "host": "imap.163.com", "port": 993, "ssl": True,
        "note": "163 client authorization code required (mail.163.com settings).",
    },
    "school": {
        "host": "", "port": 993, "ssl": True,
        "note": "Provider-dependent: check school IT docs for IMAP host/port.",
    },
}


@dataclass
class ImapConfig:
    host: str
    port: int = 993
    username: str = ""
    password: str = ""  # app password / authorization code -- never log it
    mailbox: str = "INBOX"
    use_ssl: bool = True


def config_for(provider: str, username: str, password: str, **overrides) -> ImapConfig:
    """Build an ImapConfig from a known provider preset (or overrides)."""
    preset = PROVIDERS.get(provider.lower(), {})
    return ImapConfig(
        host=overrides.get("host", preset.get("host", "")),
        port=overrides.get("port", preset.get("port", 993)),
        username=username,
        password=password,
        mailbox=overrides.get("mailbox", "INBOX"),
        use_ssl=overrides.get("ssl", preset.get("ssl", True)),
    )


def config_from_env(prefix: str = "SCHOLARFEED_IMAP_") -> ImapConfig:
    """Read IMAP settings from env vars (no credentials in files).

    Vars: <prefix>HOST, <prefix>PORT, <prefix>USER, <prefix>PASSWORD,
    <prefix>MAILBOX, <prefix>SSL (1/0).
    """
    return ImapConfig(
        host=os.environ.get(prefix + "HOST", ""),
        port=int(os.environ.get(prefix + "PORT", "993")),
        username=os.environ.get(prefix + "USER", ""),
        password=os.environ.get(prefix + "PASSWORD", ""),
        mailbox=os.environ.get(prefix + "MAILBOX", "INBOX"),
        use_ssl=os.environ.get(prefix + "SSL", "1") != "0",
    )


class ImapFetcher:
    """Minimal read-only IMAP puller (stdlib imaplib only).

    Usage:
        fetcher = ImapFetcher(config)
        with fetcher.connect() as conn:
            for raw in fetcher.fetch_unseen(conn):
                result = handle_inbound_email(raw)
    Only UNSEEN messages are fetched; marking seen is the caller's
    choice (fetch_unseen marks messages \\Seen by default in IMAP --
    pass mark_seen=False to use PEEK).
    """

    def __init__(self, config: ImapConfig):
        self.config = config

    def connect(self) -> imaplib.IMAP4:
        if self.config.use_ssl:
            ctx = ssl.create_default_context()
            conn = imaplib.IMAP4_SSL(self.config.host, self.config.port, ssl_context=ctx)
        else:
            conn = imaplib.IMAP4(self.config.host, self.config.port)
        conn.login(self.config.username, self.config.password)
        conn.select(self.config.mailbox, readonly=False)
        return conn

    def fetch_unseen(self, conn: imaplib.IMAP4, mark_seen: bool = True):
        """Yield raw RFC 822 bytes for each UNSEEN message."""
        status, data = conn.search(None, "UNSEEN")
        if status != "OK":
            return
        for num in (data[0] or b"").split():
            fetch_cmd = "(RFC822)" if mark_seen else "(BODY.PEEK[])"
            status, msg_data = conn.fetch(num, fetch_cmd)
            if status != "OK":
                continue
            for part in msg_data:
                if isinstance(part, tuple) and isinstance(part[1], bytes):
                    yield part[1]

    def fetch_all_ids(self, conn: imaplib.IMAP4, limit: int = 50) -> list[bytes]:
        status, data = conn.search(None, "ALL")
        if status != "OK":
            return []
        ids = (data[0] or b"").split()
        return ids[-limit:]
