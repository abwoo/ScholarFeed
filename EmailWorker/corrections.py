"""Manual corrections: human fix-ups for drafts a parser got wrong.

Unrecognized mail is never dropped (generic parser keeps the raw text);
when a human corrects a draft, the correction is recorded here as a
structured, append-only JSONL record so corrections are auditable and
replayable -- never silently edit a draft in place without a record.

Record format (one JSON object per line):
{
  "id": "corr-20261130-0001",          # unique, caller-assigned or auto
  "created_at": "2026-11-30T01:00:00Z", # ISO 8601 UTC
  "source_email_id": "<Message-ID or ''>",
  "parser": "generic",                  # parser that produced the draft
  "original_draft": { ... PaperDraft dict ... },
  "corrected_fields": {"title": "...", "doi": "..."},  # only changed fields
  "corrected_by": "user",               # who corrected it
  "reason": "Title was truncated by the parser",
  "status": "applied"                   # applied | pending | rejected
}
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

from .models import PaperDraft


@dataclass
class CorrectionRecord:
    id: str = ""
    created_at: str = ""
    source_email_id: str = ""
    parser: str = "generic"
    original_draft: dict = field(default_factory=dict)
    corrected_fields: dict = field(default_factory=dict)
    corrected_by: str = ""
    reason: str = ""
    status: str = "pending"  # pending | applied | rejected

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CorrectionRecord":
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def apply(self, draft: PaperDraft) -> PaperDraft:
        """Return a new PaperDraft with corrected_fields applied."""
        data = draft.to_dict()
        data.update(self.corrected_fields)
        return PaperDraft.from_dict(data)


def new_correction(
    original: PaperDraft,
    corrected_fields: dict,
    corrected_by: str = "",
    reason: str = "",
    source_email_id: str = "",
    parser: str = "generic",
    record_id: str = "",
) -> CorrectionRecord:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return CorrectionRecord(
        id=record_id or f"corr-{now[:10]}-{os.urandom(2).hex()}",
        created_at=now,
        source_email_id=source_email_id,
        parser=parser,
        original_draft=original.to_dict(),
        corrected_fields=dict(corrected_fields),
        corrected_by=corrected_by,
        reason=reason,
        status="applied",
    )


def append_correction(path: str, record: CorrectionRecord) -> None:
    """Append one record (JSONL). Creates parent dirs as needed."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")


def load_corrections(path: str) -> list[CorrectionRecord]:
    """Load all records from a JSONL file; missing file -> []."""
    if not os.path.exists(path):
        return []
    records: list[CorrectionRecord] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(CorrectionRecord.from_dict(json.loads(line)))
    return records
