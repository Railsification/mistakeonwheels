# tools/ron_burgundy/readings.py
from __future__ import annotations

__version__ = "1.1.1"

import re
from datetime import datetime, timezone

UI = re.compile(r"^(?:events|mail|chat|world|alliance notice|personal|send|starred|reports|wars|read & claim all|delete all read mail|see in.game schedule.*)$", re.I)
CLOCK = re.compile(r"\b(?:UTC\s*)?(?:Time\s*)?20\d\d[-/]\d\d[-/]\d\d\s*\d\d:\d\d(?::\d\d)?\b", re.I)
NOISE = re.compile(r"^[\W_0-9]{1,6}$")

def meaningful_lines(raw: str) -> list[str]:
    result: list[str] = []
    for line in raw.splitlines():
        line = re.sub(r"\s+", " ", line.strip()).strip(" \t|>~")
        if len(line) < 5 or len(line) > 250 or UI.fullmatch(line) or NOISE.fullmatch(line):
            continue
        if line not in result:
            result.append(line)
    return result

def extract_readings(label: str, state: str, ocr: str, when: datetime) -> list[dict]:
    """Preserve visible on-screen information, never claim unseen mail body text.

    OCR is fallible. Preserve source timestamps and review tags; stable IDs are
    computed by the caller from content, not transient scan timestamps.
    """
    if not ocr.strip():
        return []
    kind = None
    if label == "starting_screen" and state == "chat":
        kind = "chat"
    elif label.startswith("calendar_page_") and state == "calendar":
        kind = "calendar"
    elif label in ("mail_alliance", "mail_system") and state == "mail":
        kind = "mail"
    elif label == "task_list" and state == "task_list":
        kind = "task_list"
    if not kind:
        return []
    lines = meaningful_lines(ocr)
    # Refuse empty or unrecognisable pages, rather than storing blank noise.
    if not lines:
        return []
    # An OCR confidence floor: do not store single-word UI fragments as
    # independent chat posts. Preserve complete original reading for review.
    if kind == "chat" and sum(len(line.split()) >= 2 for line in lines) < 1:
        return []
    category = label.split("_",1)[1] if kind == "mail" else None
    note = {"chat":"Visible Alliance Chat (OCR — review)",
            "calendar":"Event calendar page (UTC, OCR — dates require review)",
            "task_list":"Task List (UTC, OCR — review)",
            "mail":f"{(category or '').title()} Mail list (subjects/previews ONLY, OCR — review)"}[kind]
    text = note + "\n" + "\n".join(lines[:65])
    return [{"kind": kind, "source": label, "category": category,
             "text": text[:5000], "read_utc": when.astimezone(timezone.utc).isoformat()}]
