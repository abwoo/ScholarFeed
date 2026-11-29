"""ScholarFeed Mail-to-Feed Engine package.

Entry points:
- worker.handle_inbound_email(raw_bytes) -> dict  (Backend-facing)
- worker.simulate_local_delivery(path) -> dict    (local .eml test path)
- forwarder.ImapFetcher                            (IMAP pull)
- manual_import.load_file(path)                   (manual CSV/JSON import)
- corrections.append_correction / load_corrections (manual fix-ups)
"""
from . import corrections, forwarder, manual_import, mime, models, router, worker

__all__ = [
    "corrections", "forwarder", "manual_import", "mime", "models",
    "router", "worker",
]
