"""Manual import: papers the user adds by hand (CNKI first, others later).

Why this exists: CNKI has no public API/RSS and its subscription/alert
interface availability is UNVERIFIED (see parsers/cnki.py header). Until
CNKI mail parsing is verified against a real CNKI email, the reliable path
is: user exports / copies a list -> this module turns it into PaperDrafts
-> Backend ingests them like any other draft. No scraping, no invented
DOIs: rows without a DOI keep doi="".

Accepted input files:
- JSON: a list of objects with PaperDraft field names.
- CSV: header row with PaperDraft field names (title, authors, journal,
  published_date, doi, pmid, arxiv_id, abstract_snippet, source_url).
Unknown columns are ignored; missing columns default to "".

CLI: python -m EmailWorker.manual_import papers.csv [--source-type cnki_alert]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from .models import PaperDraft, dedupe_drafts

_FIELDS = (
    "title", "authors", "journal", "published_date", "doi", "pmid",
    "arxiv_id", "abstract_snippet", "source_url", "source_type", "raw_ref",
)


def load_json(path: str, source_type: str = "manual_import") -> list[PaperDraft]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("papers", data.get("drafts", []))
    drafts: list[PaperDraft] = []
    for row in data:
        if not isinstance(row, dict):
            continue
        clean = {k: str(v).strip() for k, v in row.items() if k in _FIELDS and v is not None}
        clean.setdefault("source_type", source_type)
        if clean.get("title"):
            drafts.append(PaperDraft.from_dict(clean))
    return dedupe_drafts(drafts)


def load_csv(path: str, source_type: str = "manual_import") -> list[PaperDraft]:
    drafts: list[PaperDraft] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            clean = {k: (v or "").strip() for k, v in row.items() if k in _FIELDS}
            clean.setdefault("source_type", source_type)
            if clean.get("title"):
                drafts.append(PaperDraft.from_dict(clean))
    return dedupe_drafts(drafts)


def load_file(path: str, source_type: str = "manual_import") -> list[PaperDraft]:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        return load_json(path, source_type)
    if ext == ".csv":
        return load_csv(path, source_type)
    raise ValueError(f"Unsupported manual-import file type: {ext} (use .json or .csv)")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Manually import papers as PaperDraft JSON.")
    p.add_argument("path", help="CSV or JSON file with paper rows")
    p.add_argument("--source-type", default="manual_import")
    p.add_argument("--out", default="", help="Write drafts JSON here (default: stdout)")
    args = p.parse_args(argv)
    try:
        drafts = load_file(args.path, args.source_type)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"manual_import: {e}", file=sys.stderr)
        return 1
    payload = json.dumps([d.to_dict() for d in drafts], ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
    else:
        print(payload)
    print(f"manual_import: {len(drafts)} draft(s) from {args.path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
