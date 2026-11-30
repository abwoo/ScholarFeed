"""Subscriptions: feeds, journals, keywords, authors (OPML import lives in adapters/rss/opml.py).

iOS contract (2026-11-30, B group):
  GET /subscriptions/ returns the shape the iOS ``Subscription`` type can
  decode directly -- ``id`` is a UUID *string*, plus ``feedURL``,
  ``title``, ``sourceType`` and ``category``. The integer database key is
  kept as ``db_id`` and the old ``name``/``sources`` fields are kept, so
  existing consumers keep working.

  BREAKING CHANGE (from the pre-2026-11-30 shape): ``id`` used to be the
  raw integer database key. It is now a stable UUID string derived from
  that key with uuid5 (namespace URL, ``scholarfeed:subscription:<db id>``)
  -- the same subscription always maps to the same UUID, and the UUID
  never changes between calls. Consumers that treated ``id`` as an int
  must switch to ``db_id`` for the integer key or parse ``id`` as a UUID.
"""
import datetime as dt
import uuid
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.deps import get_db
from api.errors import (FREQUENCY_INVALID, NAME_EMPTY,
                        SUBSCRIPTION_NOT_FOUND, sync_rejection)
from models import Paper, ReadingState, Subscription, SubscriptionSource

router = APIRouter()

# Fixed namespace so uuid5 is deterministic across processes/restarts.
_SUBSCRIPTION_NAMESPACE = uuid.NAMESPACE_URL

# Stored lowercase slugs. The iOS UpdateFrequency raw values are
# capitalised ("Daily", "Alternate days"); the backend stores the
# lowercase slug and returns it verbatim — the iOS side maps it when
# decoding (follow-up for the iOS group; this router must not invent a
# second spelling).
VALID_FREQUENCIES = {"hourly", "daily", "alternate_days", "weekly", "manual"}


def normalize_frequency(value: str | None) -> str | None:
    """Normalise a frequency string to a stored slug, or None when the
    input is empty. Raises ValueError on an unknown value."""
    if value is None:
        return None
    slug = value.strip().lower().replace(" ", "_")
    if not slug:
        return None
    if slug not in VALID_FREQUENCIES:
        raise ValueError(f"unknown updateFrequency: {value!r} "
                         f"(expected one of {sorted(VALID_FREQUENCIES)})")
    return slug


def subscription_uuid(db_id: int) -> str:
    """Stable UUID string for a subscription's integer database id."""
    return str(uuid.uuid5(_SUBSCRIPTION_NAMESPACE, f"scholarfeed:subscription:{db_id}"))


def normalize_feed_url(url: str) -> str:
    """Canonical form of a feed URL for dedup and stable ids: strip
    surrounding whitespace, lowercase scheme and host, keep path / query /
    fragment (including case) verbatim. The iOS client mirrors this exact
    rule (see iOS/Core/UUIDv5.swift); unparseable input is returned
    stripped, never raised on."""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.scheme and not parts.netloc:
        return url
    host = (parts.hostname or "").lower()
    if ":" in host:  # IPv6 literal: re-add the brackets urlsplit stripped
        host = f"[{host}]"
    netloc = ""
    if parts.username:
        # The password is NEVER persisted or echoed: a feed URL with
        # embedded credentials keeps only the username.
        netloc += parts.username + "@"
    netloc += host
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment))


def sanitize_url(url: str | None) -> str | None:
    """Strip any embedded password from a URL before it is stored or
    returned (same rule as :func:`normalize_feed_url`)."""
    if not url:
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.password:
        return url
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = (parts.username + "@") if parts.username else ""
    netloc += host
    if parts.port:
        netloc += f":{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query,
                       parts.fragment))


def subscription_uuid_for_url(url: str) -> str:
    """Stable UUID string for a feed URL: the same namespace + uuid5 call
    shape as :func:`subscription_uuid`, keyed on the normalised URL
    instead of the integer db id. The same URL always maps to the same
    UUID on any machine and before any row exists, so OPML re-imports
    (backend + iOS) can dedup on the id itself instead of minting a new
    one per import. ``""`` maps to the uuid5 of the empty name; callers
    should skip empty URLs before calling this."""
    return str(uuid.uuid5(_SUBSCRIPTION_NAMESPACE,
                          f"scholarfeed:subscription:url:{normalize_feed_url(url)}"))


def resolve_subscription(db: Session, user_id: int, subscription_id: str) -> Subscription | None:
    """Resolve a subscription by integer db_id or by its stable UUID string
    (the ``id`` the API returns). None when it belongs to nobody or to
    another user. Soft-deleted rows (tombstones, see ``deleted_at``) never
    resolve here: PATCH / DELETE on one is a 404, exactly as if the row
    were gone — only the sync endpoint sees tombstones."""
    target = resolve_subscription_any(db, user_id, subscription_id)
    if target is not None and target.deleted_at is not None:
        return None
    return target


def resolve_subscription_any(db: Session, user_id: int, subscription_id: str) -> Subscription | None:
    """Same as :func:`resolve_subscription` but tombstones resolve too.
    Only the sync endpoint uses this: it needs to see a deleted row to
    decide resurrect-vs-reject by ``updated_at``. Resolution order:
    ``client_uuid`` first (the iOS device's UUID, stored verbatim on
    create/sync), then the stable uuid5(db id), then the integer db id."""
    ident = (subscription_id or "").strip()
    if not ident:
        return None
    target = (db.query(Subscription)
              .filter(Subscription.user_id == user_id,
                      Subscription.client_uuid == ident).first())
    if target is not None:
        return target
    if ident.isdigit():
        target = (db.query(Subscription)
                  .filter(Subscription.user_id == user_id,
                          Subscription.id == int(ident)).first())
        if target is not None:
            return target
    for s in db.query(Subscription).filter(Subscription.user_id == user_id).all():
        if subscription_uuid(s.id) == ident:
            return s
    return None


def _epoch() -> "dt.datetime":
    return dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def _parse_iso(value: str | None) -> "dt.datetime | None":
    """Parse an ISO-8601 timestamp (trailing ``Z`` accepted) to an aware
    datetime. None for empty / unparseable input — sync callers treat
    that as "no timestamp" (epoch for comparisons, never a crash)."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def _row_updated_at(s: Subscription) -> "dt.datetime":
    """The row's last-write stamp for last-writer-wins. Rows written
    before ``updated_at`` was ever populated read as epoch, so any real
    client timestamp beats them."""
    value = s.updated_at
    if value is None:
        return _epoch()
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value


def subscription_source_ids(s: Subscription) -> list[str]:
    """The SubscriptionSource.source_id strings owned by this subscription
    (feed URLs, ISSNs, query keys) — the keys Paper.source_id is stamped
    with at ingest, so these are what per-subscription paper queries
    filter on."""
    return [x.source_id for x in s.sources]


def unread_counts_for_user(db: Session, user_id: int) -> dict[int, int]:
    """Unread paper count per subscription db_id for one user.

    A paper is unread when there is no ReadingState row with read=True
    for this user + paper (absence of a row means unread — nothing is
    ever pre-marked read). A paper counts for a subscription when its
    Paper.source_id is one of that subscription's source strings.
    Papers with no source_id belong to no subscription and appear only
    in the total, never in a per-subscription count.
    """
    from sqlalchemy import func as _func
    read_ids = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    subs = (db.query(Subscription)
            .filter(Subscription.user_id == user_id,
                    Subscription.deleted_at.is_(None)).all())
    # One aggregate query for all subscriptions: unread papers grouped
    # by source_id, instead of one COUNT per subscription.
    wanted_all: set[str] = set()
    for s in subs:
        wanted_all.update(subscription_source_ids(s))
    per_source: dict[str, int] = {}
    if wanted_all:
        q = (db.query(Paper.source_id, _func.count(Paper.id))
             .filter(Paper.source_id.in_(wanted_all)))
        if read_ids:
            q = q.filter(~Paper.id.in_(read_ids))
        per_source = {sid: n for sid, n in
                      q.group_by(Paper.source_id).all() if sid is not None}
    counts: dict[int, int] = {}
    for s in subs:
        counts[s.id] = sum(per_source.get(sid, 0)
                           for sid in subscription_source_ids(s))
    return counts


def total_unread_for_user(db: Session, user_id: int) -> int:
    """Unread papers for the user across the whole library, including
    papers with no source_id (unassigned to any subscription)."""
    read_ids = {r[0] for r in db.query(ReadingState.paper_id).filter(
        ReadingState.user_id == user_id, ReadingState.read == True).all()}  # noqa: E712
    q = db.query(Paper.id)
    if read_ids:
        q = q.filter(~Paper.id.in_(read_ids))
    return q.count()


def _iso(value) -> str | None:
    if value is None:
        return None
    text = value.isoformat()
    if getattr(value, "tzinfo", None) is None:
        return text + "Z"
    return text.replace("+00:00", "Z")


def subscription_to_dict(s: Subscription, unread_count: int | None = None) -> dict:
    """Serialise one Subscription in the iOS-decodable shape.

    ``feedURL`` is the first feed-like source (RSS/Atom/JSON Feed whose
    source_id is an http(s) URL); keyword/journal/author subscriptions
    have no feed URL and get ``None`` rather than an invented URL.
    ``sourceType`` is the first source's backend type string (e.g. "rss",
    "pubmed", "arxiv"); with no sources it falls back to the ``kind``.
    ``category`` is the first source's OPML category, if any.
    ``websiteURL`` / ``updateFrequency`` / ``lastCheckedAt`` are the
    persisted Subscription columns (websiteURL comes from the OPML
    htmlUrl on import); ``unreadCount`` is computed from ReadingState
    when the caller passes it, and None when the caller did not ask
    (single-subscription writes pass it; keep None honest rather than
    inventing 0 for a subscription whose papers were never counted).
    """
    feed_url = None
    source_type = None
    category = None
    for x in s.sources:
        if source_type is None:
            source_type = x.source_type.value
        if category is None:
            category = x.category
        if feed_url is None and x.source_type.value in ("rss", "atom", "json_feed"):
            if isinstance(x.source_id, str) and x.source_id.startswith(("http://", "https://")):
                feed_url = sanitize_url(x.source_id)
    return {
        # identity -- UUID string is the contract; db_id is the integer PK
        "id": subscription_uuid(s.id), "db_id": s.id,
        # Sync keys: the iOS client's UUID for this row (None for rows
        # created before sync existed), the last-write stamp the sync
        # protocol compares, and the tombstone (deleted_at set means this
        # row is a deletion marker, only ever returned by POST /sync).
        "client_uuid": s.client_uuid, "clientUUID": s.client_uuid,
        "updated_at": _iso(s.updated_at), "updatedAt": _iso(s.updated_at),
        "deleted_at": _iso(s.deleted_at), "deletedAt": _iso(s.deleted_at),
        "is_deleted": s.deleted_at is not None, "isDeleted": s.deleted_at is not None,
        "title": s.name, "name": s.name,
        "kind": s.kind, "enabled": s.enabled,
        "feedURL": feed_url, "feedUrl": feed_url,
        "sourceType": source_type if source_type is not None else s.kind,
        "category": category,
        "websiteURL": s.website_url, "websiteUrl": s.website_url,
        "website_url": s.website_url,
        "updateFrequency": s.update_frequency or "daily",
        "update_frequency": s.update_frequency or "daily",
        "lastCheckedAt": _iso(s.last_checked_at),
        "last_checked_at": _iso(s.last_checked_at),
        "unreadCount": unread_count, "unread_count": unread_count,
        "sources": [{"type": x.source_type.value, "id": sanitize_url(x.source_id)}
                    for x in s.sources],
    }


@router.get("/unread-counts")
def get_unread_counts(user_id: int = 1, db: Session = Depends(get_db)):
    """Unread counts per subscription plus the library total.

    ``counts`` is one entry per subscription the user owns (even with 0
    sources / 0 unread); ``total_unread`` counts every unread paper in
    the library, including papers with no source_id that belong to no
    subscription — so the per-subscription numbers may sum to less than
    the total, never more.
    """
    subs = (db.query(Subscription)
            .filter(Subscription.user_id == user_id,
                    Subscription.deleted_at.is_(None)).all())
    counts = unread_counts_for_user(db, user_id)
    return {"total_unread": total_unread_for_user(db, user_id),
            "counts": [{"subscription_id": s.id, "id": subscription_uuid(s.id),
                        "title": s.name, "unread": counts.get(s.id, 0)}
                       for s in subs]}


@router.get("/")
def list_subscriptions(user_id: int = 1, db: Session = Depends(get_db)):
    rows = (db.query(Subscription)
            .filter(Subscription.user_id == user_id,
                    Subscription.deleted_at.is_(None)).all())
    counts = unread_counts_for_user(db, user_id)
    return [subscription_to_dict(s, unread_count=counts.get(s.id, 0)) for s in rows]


@router.post("/")
def create_subscription(name: str, kind: str = "feed", user_id: int = 1,
                        feedURL: str | None = None, websiteURL: str | None = None,
                        updateFrequency: str | None = None,
                        clientUUID: str | None = None,
                        db: Session = Depends(get_db)):
    """Create a subscription. ``feedURL`` (when given) also creates the
    SubscriptionSource row, so the subscription is immediately pollable
    — previously only the Subscription row was created and the feed URL
    had nowhere to live. ``websiteURL`` is stored as-is; ``updateFrequency``
    defaults to "daily" and must be one of hourly / daily /
    alternate_days / weekly / manual (400 otherwise). ``clientUUID`` (the
    iOS client's UUID for this subscription) is stored verbatim when
    given, so a later sync change carrying that UUID resolves to this
    row instead of creating a duplicate."""
    from models import SourceType
    try:
        frequency = normalize_frequency(updateFrequency) or "daily"
    except ValueError:
        raise HTTPException(status_code=400, detail=FREQUENCY_INVALID)
    s = Subscription(user_id=user_id, name=name, kind=kind,
                     website_url=(websiteURL or "").strip() or None,
                     update_frequency=frequency,
                     client_uuid=(clientUUID or "").strip() or None)
    db.add(s)
    db.flush()
    if (feedURL or "").strip():
        url = normalize_feed_url(feedURL)
        db.add(SubscriptionSource(subscription_id=s.id, source_type=SourceType.RSS,
                                  source_id=url))
    db.commit()
    db.refresh(s)
    return subscription_to_dict(s, unread_count=0)


class SubscriptionPatch(BaseModel):
    """PATCH /subscriptions/{id} body. Every field is optional; only
    fields present in the JSON are changed. ``name`` and ``title`` are
    aliases for the same rename. ``category`` is stored on the
    subscription's SubscriptionSource rows (there is no category column
    on Subscription itself), so patching it re-categorises all of the
    subscription's sources at once."""
    name: str | None = None
    title: str | None = None
    category: str | None = None
    websiteURL: str | None = None
    updateFrequency: str | None = None
    enabled: bool | None = None


@router.patch("/{subscription_id}")
def patch_subscription(subscription_id: str, patch: SubscriptionPatch,
                       user_id: int = 1, db: Session = Depends(get_db)):
    """Rename, re-categorise, re-point the website URL, change the update
    frequency, or enable/pause a subscription. 404 when the id belongs
    to nobody or to another user; 400 on an unknown updateFrequency."""
    target = resolve_subscription(db, user_id, subscription_id)
    if target is None:
        raise HTTPException(status_code=404, detail=SUBSCRIPTION_NOT_FOUND)
    if patch.name is not None or patch.title is not None:
        new_name = (patch.name if patch.name is not None else patch.title or "").strip()
        if not new_name:
            raise HTTPException(status_code=400, detail=NAME_EMPTY)
        target.name = new_name
    if patch.category is not None:
        category = patch.category.strip() or None
        for src in target.sources:
            src.category = category
    if patch.websiteURL is not None:
        target.website_url = patch.websiteURL.strip() or None
    if patch.updateFrequency is not None:
        try:
            target.update_frequency = normalize_frequency(patch.updateFrequency) or "daily"
        except ValueError:
            raise HTTPException(status_code=400, detail=FREQUENCY_INVALID)
    if patch.enabled is not None:
        target.enabled = patch.enabled
    db.commit()
    db.refresh(target)
    counts = unread_counts_for_user(db, user_id)
    return subscription_to_dict(target, unread_count=counts.get(target.id, 0))


@router.delete("/{subscription_id}")
def delete_subscription(subscription_id: str, user_id: int = 1, db: Session = Depends(get_db)):
    """Soft-delete one of the user's subscriptions, by integer ``db_id``
    or by its stable UUID string (the ``id`` the API returns; the iOS
    client only holds the UUID). The row is kept as a tombstone
    (``deleted_at`` set, ``enabled`` False) so other devices learn the
    deletion on their next sync; its sources are removed at delete time,
    papers already in the library are untouched, and the user's
    collections are untouched — a group that loses its last feed simply
    reports ``feed_count`` 0. 404 when the id belongs to nobody, to
    another user, or to an already-deleted subscription. After a
    successful delete the subscription no longer appears in
    GET /subscriptions/ or GET /feeds/.
    """
    from fastapi import HTTPException
    target = resolve_subscription(db, user_id, subscription_id)
    if target is None:
        raise HTTPException(status_code=404, detail=SUBSCRIPTION_NOT_FOUND)
    # Read the return values first: after commit the row is a tombstone
    # and its sources are gone.
    deleted_uuid = subscription_uuid(target.id)
    deleted_db_id = target.id
    deleted_title = target.name
    _soft_delete(db, target, dt.datetime.now(dt.timezone.utc))
    db.commit()
    return {"deleted": deleted_uuid, "db_id": deleted_db_id,
            "title": deleted_title,
            "deleted_at": _iso(target.deleted_at), "is_deleted": True}


def _soft_delete(db: Session, target: Subscription, when: "dt.datetime") -> None:
    """Turn a row into a tombstone: mark it deleted (and disabled, so
    the scheduler never polls it again), drop its sources, and stamp
    ``updated_at`` with the deletion time so last-writer-wins compares
    the deletion against later edits on the same clock. Does not commit:
    the caller owns the transaction."""
    for src in list(target.sources):
        db.delete(src)
    target.deleted_at = when
    target.enabled = False
    target.updated_at = when


def _apply_feed_url(db: Session, target: Subscription, feed_url: str | None) -> None:
    """Point a subscription at a feed URL during sync: update the first
    feed-like source in place when one exists (the id never changes),
    otherwise add an RSS source row. No-op when no URL is given — a
    change that carries no feedURL is not a request to clear it."""
    if not (feed_url or "").strip():
        return
    url = normalize_feed_url(feed_url)
    feed_types = ("rss", "atom", "json_feed")
    existing = next((x for x in target.sources
                     if x.source_type.value in feed_types), None)
    if existing is not None:
        existing.source_id = url
        return
    from models import SourceType
    db.add(SubscriptionSource(subscription_id=target.id, source_type=SourceType.RSS,
                              source_id=url))


class SyncChange(BaseModel):
    """One local change in a POST /subscriptions/sync request. ``id`` is
    the iOS client's UUID for the subscription (its ``client_uuid``; for
    a subscription first created on the backend it is the stable uuid5
    ``id`` the API returns). Every content field is optional: a change
    only carries what the client changed. ``updated_at`` is the client's
    last-write stamp for this change; ``deleted_at`` / ``is_deleted``
    marks a deletion (tombstone). A change with no usable timestamp is
    treated as epoch-old, so it never beats a real server write."""
    id: str
    title: str | None = None
    feedURL: str | None = None
    feedUrl: str | None = None
    websiteURL: str | None = None
    updateFrequency: str | None = None
    enabled: bool | None = None
    category: str | None = None
    updated_at: str | None = None
    updatedAt: str | None = None
    deleted_at: str | None = None
    deletedAt: str | None = None
    is_deleted: bool | None = None
    isDeleted: bool | None = None

    def change_updated_at(self) -> "dt.datetime":
        return _parse_iso(self.updated_at) or _parse_iso(self.updatedAt) or _epoch()

    def change_deleted_at(self) -> "dt.datetime | None":
        return _parse_iso(self.deleted_at) or _parse_iso(self.deletedAt)

    def change_is_deleted(self) -> bool:
        return bool(self.is_deleted or self.isDeleted or self.change_deleted_at() is not None)

    def change_feed_url(self) -> str | None:
        return self.feedURL if self.feedURL is not None else self.feedUrl


class SyncRequest(BaseModel):
    """POST /subscriptions/sync body. ``changes`` are the client's local
    changes since its last sync (each keyed by the client's UUID);
    ``since`` is the client's last-sync watermark — the server returns
    every subscription (including tombstones) whose ``updated_at`` is
    newer than it, so the client can apply remote wins and deletions.
    ``since`` null means "first sync": all rows are returned."""
    changes: list[SyncChange] = []
    since: str | None = None


@router.post("/sync")
def sync_subscriptions(payload: SyncRequest, user_id: int = 1,
                       db: Session = Depends(get_db)):
    """Bidirectional subscription sync (2026-11-30, C group).

    Direction: neither side is master. Key is the subscription UUID
    (the client's UUID, stored as ``client_uuid``; backend-created rows
    resolve by their stable uuid5 ``id``). Conflict rule is
    last-writer-wins on ``updated_at``: the newer change wins, the loser
    is reported in ``rejected`` and its winning remote version is
    returned in ``changes``. Ties go to the INCOMING change: a pushed
    change with local_ts == remote_ts is applied (the ``<`` below
    rejects only strictly-older pushes), which mirrors the iOS client's
    rule (it applies a pulled change when remoteAt >= its local stamp,
    tombstones included). The two sides must stay mirror images — a tie
    is deterministic for a given push order (the last pusher wins) but
    order-dependent, not content-determined; flipping one side's tie
    rule would make a tie flip-flop between push and pull. Deletion is
    a tombstone: a deleted change soft-deletes the row (sources removed,
    ``deleted_at`` set) and the tombstone is returned to other devices
    until they apply it; a local edit newer than a tombstone resurrects
    the row (tombstone cleared).
    A single bad change (unknown frequency, empty name) is rejected
    individually — it never fails the whole batch or discards the
    client's other changes. The server never deletes a row outright.
    """
    applied: list[str] = []
    rejected: list[dict] = []
    # Rows whose remote version won a conflict. Their winning version
    # is ALWAYS returned in `changes`, even when it is older than
    # `since`: the client's watermark may already be past the row's
    # updated_at (server-time watermark + concurrent edits), and
    # filtering it out would leave the client holding its losing local
    # value forever — every later push would be rejected again and every
    # later pull would skip the winner.
    rejected_targets: list[Subscription] = []
    id_map: dict[str, str] = {}

    for change in payload.changes:
        client_id = (change.id or "").strip()
        if not client_id:
            rejected.append(sync_rejection(change.id, "missing_id"))
            continue
        local_ts = change.change_updated_at()
        target = resolve_subscription_any(db, user_id, client_id)
        if target is None:
            if change.change_is_deleted():
                # Deleting something the server never had: acknowledge
                # it so the client can purge its tombstone. No row, no-op.
                applied.append(client_id)
                continue
            title = (change.title or "").strip()
            if not title:
                rejected.append(sync_rejection(client_id, "empty_name"))
                continue
            try:
                frequency = normalize_frequency(change.updateFrequency) or "daily"
            except ValueError:
                rejected.append(sync_rejection(client_id, "unknown_frequency"))
                continue
            target = Subscription(user_id=user_id, name=title, kind="feed",
                                  website_url=(change.websiteURL or "").strip() or None,
                                  update_frequency=frequency,
                                  enabled=change.enabled if change.enabled is not None else True,
                                  client_uuid=client_id)
            target.updated_at = local_ts
            db.add(target)
            db.flush()
            _apply_feed_url(db, target, change.change_feed_url())
            if change.category is not None:
                for src in target.sources:
                    src.category = change.category.strip() or None
            id_map[client_id] = subscription_uuid(target.id)
            applied.append(client_id)
            continue
        remote_ts = _row_updated_at(target)
        if local_ts < remote_ts:
            rejected.append(sync_rejection(client_id, "remote_newer"))
            rejected_targets.append(target)
            continue
        if change.change_is_deleted():
            deleted_at = change.change_deleted_at() or local_ts
            _soft_delete(db, target, deleted_at)
            applied.append(client_id)
            continue
        # Resurrect: a live edit newer than the tombstone clears it.
        if target.deleted_at is not None:
            target.deleted_at = None
            target.enabled = True
        if change.title is not None:
            new_name = change.title.strip()
            if not new_name:
                rejected.append(sync_rejection(client_id, "empty_name"))
                continue
            target.name = new_name
        if change.websiteURL is not None:
            target.website_url = change.websiteURL.strip() or None
        if change.updateFrequency is not None:
            try:
                target.update_frequency = normalize_frequency(change.updateFrequency) or "daily"
            except ValueError:
                rejected.append(sync_rejection(client_id, "unknown_frequency"))
                continue
        if change.enabled is not None:
            target.enabled = change.enabled
        _apply_feed_url(db, target, change.change_feed_url())
        if change.category is not None:
            for src in target.sources:
                src.category = change.category.strip() or None
        target.updated_at = local_ts
        applied.append(client_id)
    db.commit()
    # Recompute after the commit: counts taken before the loop are a
    # stale snapshot of the pre-sync library.
    counts = unread_counts_for_user(db, user_id)

    since = _parse_iso(payload.since)
    rows = (db.query(Subscription)
            .filter(Subscription.user_id == user_id).all())
    rejected_ids = {subscription_uuid(s.id) for s in rejected_targets}
    remote = [subscription_to_dict(s, unread_count=counts.get(s.id))
              for s in rows
              if since is None or _row_updated_at(s) > since
              or subscription_uuid(s.id) in rejected_ids]
    return {"applied": applied, "rejected": rejected, "changes": remote,
            "id_map": id_map,
            "server_time": _iso(dt.datetime.now(dt.timezone.utc))}
