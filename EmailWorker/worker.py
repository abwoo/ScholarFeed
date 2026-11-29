"""Cloudflare Email Workers entry point + local simulation.

DEPLOYMENT PREMISE -- READ FIRST:
- Cloudflare Email Workers run JavaScript/TypeScript, NOT Python. This
  file is the *processing core*: `handle_inbound_email(raw_bytes)` takes
  raw RFC 822 bytes and returns the structured JSON task Backend consumes.
- To deploy on Cloudflare you need TWO pieces (see README.md):
  1. `cloudflare_worker.js` (in this directory) -- the real Cloudflare
     Email Worker entrypoint. It receives the inbound email and POSTs the
     raw MIME to this Python service.
  2. This Python code running somewhere reachable (Cloudflare Workers
     cannot run it; use a small VPS / Cloud Run / Fly.io container, or
     any host that can run Python 3.10+).
- Deployment is BLOCKED until the user provides: a Cloudflare-managed
  domain, and the forwarding/destination address (see README.md).
  Until then, use LOCAL SIMULATION below: drop .eml files in a folder
  and run `python -m EmailWorker.worker --local-dir samples/`.

Public interface (for Backend -- see README.md "Backend 调用接口"):
    handle_inbound_email(raw: bytes) -> dict
        {"status": "ok"|"error", "parser": str, "drafts": [PaperDraft dicts],
         "errors": [str], "message_id": str}
    handle_parsed_email(parsed: ParsedEmail) -> dict   (same, from ParsedEmail)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .mime import ParsedEmail, parse_email_bytes, parse_email_file
from .models import dedupe_drafts
from .parsers import REGISTRY
from .router import route


def handle_parsed_email(email: ParsedEmail) -> dict:
    """Route + parse one email. Never raises: errors are reported in-band."""
    parser_name = route(email)
    module = REGISTRY.get(parser_name, REGISTRY["generic"])
    errors: list[str] = []
    try:
        drafts = module.parse(email)
    except Exception as e:  # a parser must never take the worker down
        errors.append(f"{parser_name} parser failed: {e}")
        drafts = []
    if not drafts:
        # Nothing parsed: keep the raw mail as one generic draft so the
        # email is never silently lost.
        try:
            drafts = REGISTRY["generic"].parse(email)
        except Exception as e:
            errors.append(f"generic parser failed: {e}")
    drafts = dedupe_drafts(drafts)
    return {
        "status": "ok" if not errors else "partial",
        "parser": parser_name,
        "drafts": [d.to_dict() for d in drafts],
        "errors": errors,
        "message_id": email.message_id,
        "from": email.from_addr,
        "subject": email.subject,
    }


def handle_inbound_email(raw: bytes) -> dict:
    """Cloudflare-side entry: raw inbound email bytes -> structured task."""
    if not raw:
        return {"status": "error", "parser": "", "drafts": [],
                "errors": ["empty email payload"], "message_id": ""}
    try:
        email = parse_email_bytes(raw)
    except Exception as e:
        return {"status": "error", "parser": "", "drafts": [],
                "errors": [f"MIME parse failed: {e}"], "message_id": ""}
    return handle_parsed_email(email)


def simulate_local_delivery(path: str) -> dict:
    """Local test path: parse a .eml file exactly as inbound mail."""
    email = parse_email_file(path)
    result = handle_parsed_email(email)
    result["local_file"] = os.path.abspath(path)
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Mail-to-Feed Engine (local simulation).")
    p.add_argument("--eml", default="", help="Single .eml file to process")
    p.add_argument("--local-dir", default="", help="Directory of .eml files to process")
    p.add_argument("--out", default="", help="Write results JSON here (default: stdout)")
    args = p.parse_args(argv)

    results: list[dict] = []
    if args.eml:
        results.append(simulate_local_delivery(args.eml))
    if args.local_dir:
        for name in sorted(os.listdir(args.local_dir)):
            if name.lower().endswith((".eml", ".txt")):
                results.append(simulate_local_delivery(os.path.join(args.local_dir, name)))
    if not results:
        print("worker: pass --eml <file> or --local-dir <dir>", file=sys.stderr)
        return 2
    payload = json.dumps(results, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
    else:
        print(payload)
    total = sum(len(r["drafts"]) for r in results)
    print(f"worker: {len(results)} email(s) -> {total} draft(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
