#!/usr/bin/env python3
"""Demo seed: 5 public, generic example sources — NOT a personal subscription list.

ScholarFeed ships empty by default: no journals, keywords, or OPML are
pre-installed. This script exists only so a new install can be smoke-tested
with well-known public feeds. All 5 sources are free and public; none requires
an institutional account, API key, or paid subscription.

Demo sources (examples only — the user replaces them with their own).
They carry NO preset category: even an explicit --write inserts them
ungrouped (category NULL). Groups are created by the user (OPML import
or POST /feeds/collections), never seeded.
  1. Nature — journal RSS (https://www.nature.com/nature.rss)
  2. Science — journal RSS (https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=science)
  3. arXiv cs.AI — preprint API query (https://export.arxiv.org/api/query?search_query=cat:cs.AI)
  4. bioRxiv — preprint RSS (https://www.biorxiv.org/rss)
  5. PubMed — example search (e.g. "neuroscience", via E-utilities; no key needed)

Default behaviour is --dry-run: print the 5 sources and exit without writing
anything. Pass --write to actually insert them as a Subscription for
--user-id (default 1). Requires a configured database (see api/deps.py).
"""
from __future__ import annotations

import argparse

DEMO_SOURCES = [
    ("Nature", "rss", "https://www.nature.com/nature.rss"),
    ("Science", "rss", "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=science"),
    ("arXiv cs.AI", "arxiv", "https://export.arxiv.org/api/query?search_query=cat:cs.AI"),
    ("bioRxiv", "rss", "https://www.biorxiv.org/rss"),
    ("PubMed: neuroscience", "pubmed", "neuroscience"),
]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--user-id", type=int, default=1)
    p.add_argument("--write", action="store_true",
                   help="Actually insert the demo sources (default is dry-run).")
    args = p.parse_args()
    print("ScholarFeed demo seed — 5 public example sources (no personal data):")
    for title, kind, source_id in DEMO_SOURCES:
        print(f"  {title} ({kind}): {source_id}")
    if not args.write:
        print("dry-run: no DB writes (pass --write to insert)")
        return 0
    import pathlib
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
    from api.deps import SessionLocal, init_db
    from models import Subscription, SubscriptionSource
    # Ensure the schema exists first: without this, --write on a fresh
    # deploy failed with a raw "no such table" traceback. init_db() is
    # idempotent (create_all, checkfirst).
    try:
        init_db()
    except Exception as exc:
        print(f"数据库不可用，无法建表（请检查 DATABASE_URL 与数据库是否已启动）: {exc}")
        return 1
    db = SessionLocal()
    try:
        # Idempotent: a second --write must not mint a duplicate
        # "Demo sources" subscription with the same 5 sources.
        existing = db.query(Subscription).filter(
            Subscription.user_id == args.user_id,
            Subscription.name == "Demo sources").first()
        if existing is not None:
            print(f"已存在 Demo sources 订阅（id={existing.id}），跳过，不重复插入。")
            return 0
        sub = Subscription(user_id=args.user_id, name="Demo sources", kind="feed")
        db.add(sub)
        db.flush()
        for title, kind, source_id in DEMO_SOURCES:
            db.add(SubscriptionSource(subscription_id=sub.id, source_type=kind,
                                      source_id=source_id, category=None))
        db.commit()
        print(f"inserted subscription {sub.id} with {len(DEMO_SOURCES)} demo sources")
    except Exception as exc:
        db.rollback()
        print(f"写入 demo 订阅失败（已回滚，未留半份数据）: {exc}")
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
