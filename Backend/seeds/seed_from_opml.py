#!/usr/bin/env python3
"""Seed subscriptions from an OPML file (default: FeedFlow_Usable_v2.opml).

Counts are computed by real parsing — the script prints categories, feeds and deduped
URLs; no count is hardcoded. --dry-run prints only; without it, rows are inserted
into Subscription/SubscriptionSource for user_id (default 1).
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from adapters.rss.opml import parse_opml  # noqa: E402

DEFAULT_OPML = (pathlib.Path(__file__).resolve().parents[3]
                / "literature-subscriptions" / "feedflow-audit" / "FeedFlow_Usable_v2.opml")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--opml", type=pathlib.Path, default=DEFAULT_OPML)
    p.add_argument("--user-id", type=int, default=1)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    result = parse_opml(args.opml)
    print(f"OPML: {args.opml}")
    print(f"categories: {result['categories']}")
    print(f"feeds: {result['feeds']}")
    print(f"unique_urls (deduped): {result['unique_urls']}")
    print(f"category names: {', '.join(result['category_names'])}")
    if args.dry_run:
        print("dry-run: no DB writes")
        return 0
    from api.deps import SessionLocal
    from models import Subscription, SubscriptionSource
    db = SessionLocal()
    try:
        sub = Subscription(user_id=args.user_id, name="FeedFlow OPML import", kind="feed")
        db.add(sub)
        db.flush()
        inserted = 0
        for e in result["entries"]:
            db.add(SubscriptionSource(subscription_id=sub.id, source_type="rss",
                                      source_id=e["url"], category=e["category"]))
            inserted += 1
        db.commit()
        print(f"inserted subscription {sub.id} with {inserted} sources")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
