# adapters/email/ — thin placeholder only

Email parsing (MIME/IMAP/provider login, TOC-alert extraction) is **team C's work in
EmailWorker/**. This package contains only:

- `email_adapter.py` — `EmailAdapterProtocol` (the interface EmailWorker implements) and
  `EmailAdapterPlaceholder` (registered so the registry knows the `email` type; `fetch()`
  raises `NotImplementedError` by design).
- No parser, no credentials, no mailbox access here.

Backend consumes parsed papers from EmailWorker as `RawItem`s through the normal
normalisation / dedup pipeline, exactly like any other adapter.
