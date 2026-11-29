#!/usr/bin/env python3
"""Seed journals (280) + keywords (520) from literature-subscriptions/*.txt.

Counts are computed by real file parsing. Keywords are stored as ResearchInterest
rows (cluster left empty — cluster assignment lives in intelligence/classification.py).
--dry-run prints only.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

BASE = pathlib.Path(__file__).resolve().parents[3] / "literature-subscriptions"


def load_lines(path: pathlib.Path) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and line not in seen:
            seen.add(line)
            out.append(line)
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--journals", type=pathlib.Path, default=BASE / "journals.txt")
    p.add_argument("--keywords", type=pathlib.Path, default=BASE / "keywords.txt")
    p.add_argument("--user-id", type=int, default=1)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    journals = load_lines(args.journals)
    keywords = load_lines(args.keywords)
    print(f"journals file: {args.journals} -> {len(journals)} unique")
    print(f"keywords file: {args.keywords} -> {len(keywords)} unique")
    if args.dry_run:
        print("dry-run: no DB writes")
        return 0
    from api.deps import SessionLocal
    from models import Journal, ResearchInterest
    db = SessionLocal()
    try:
        for name in journals:
            if not db.query(Journal).filter_by(name=name).first():
                db.add(Journal(name=name))
        for kw in keywords:
            if not db.query(ResearchInterest).filter_by(user_id=args.user_id, keyword=kw).first():
                db.add(ResearchInterest(user_id=args.user_id, keyword=kw))
        db.commit()
        print(f"seeded {len(journals)} journals, {len(keywords)} keywords")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
