# tools/ron_burgundy/event_intelligence.py
from __future__ import annotations
__version__ = '1.0.0'
"""Conservative UTC Task List slot extraction and untrusted alliance-plan leads.

Reading OCR is evidence, not an instruction. A date needs an explicit year,
clock, matching event and a nearby Legion identifier to count as a battle slot.
Unverified chat/notice text is offered for officer review, never auto-enforced.
"""
import re
import hashlib
from datetime import datetime, timezone, timedelta
from event_rules import match, canonical

UTC = timezone.utc
BATTLE_NAMES = {'Foundry Battle', 'Canyon Clash', 'Tundra Arms League',
                'Frostdragon Tyrant', 'Fortress Battles', 'Sunfire Castle'}
DATE_CLOCK = re.compile(r'\b(20\d\d)[/-](0?[1-9]|1[0-2])[/-](0?[1-9]|[12]\d|3[01])\s*(?:,|at|[-–])?\s*([01]?\d|2[0-3]):([0-5]\d)\b', re.I)
LEGION = re.compile(r'\b(?:legion|lg)\s*([12])\b', re.I)
NOTICE = re.compile(r'\b(?:brothers?\s+in\s+arms|\bBiA\b|\bSvS\b|state\s+vs\s+state|svs\s+prep)\b',re.I)
NAME = re.compile(r'\bTanke\b',re.I)


def task_battle_slots(text: str, *, now=None) -> list[dict]:
    """Only explicit UTC task dates attached to a known battle are usable.

    Calendar banners and generic day labels must not become battle hours.
    """
    if not isinstance(text, str): return []
    now = now or datetime.now(UTC)
    lines = [re.sub(r'\s+', ' ', line).strip() for line in text.splitlines() if line.strip()]
    has_utc = bool(re.search(r'\bUTC\b', text, re.I))
    if not has_utc: return []
    result = {}
    for idx, line in enumerate(lines):
        # The live UTC clock on the task header is never a battle slot.
        if re.search(r'\bUTC\s+Time\b',line,re.I):continue
        for stamp in DATE_CLOCK.finditer(line):
            try:
                start = datetime(*map(int, stamp.groups()), tzinfo=UTC)
            except ValueError:
                continue
            if not -timedelta(hours=2) <= start-now <= timedelta(days=30):
                continue
            context = ' '.join(lines[max(0, idx-6):idx+1])
            # Find the nearest named event rather than associating one timestamp
            # with every title anywhere on the screen.
            found = []
            for at in range(max(0, idx-7), idx+1):
                row = lines[at]
                for raw in BATTLE_NAMES:
                    if canonical(raw) in canonical(row):
                        found.append((abs(at-idx), raw))
            if not found:continue
            _, raw = sorted(found)[0]
            title, _ = match(raw)
            legion = next((m for at in range(idx,max(-1,idx-3),-1)
                           if (m:=LEGION.search(lines[at]))), None)
            # A generic date in the task list may describe a phase deadline,
            # not an actual match time. Demand a battle indicator, too.
            if not re.search(r'\b(?:battle|match|legion|frostdragon\s+capital)\b', context, re.I):
                continue
            # Foundry/Canyon/Tundra League show two simultaneous independent slots.
            # Refuse to assign a generic shared hour to an unspecified legion.
            if title in {'Foundry Battle','Canyon Clash','Tundra Arms League'} and not legion:
                continue
            side = int(legion.group(1)) if legion else 0
            key=(title,side)
            result[key] = {'title': title, 'legion': side,
                           'start_utc': start.isoformat(), 'source': 'task_list_utc',
                           'observed_utc': now.isoformat()}
    return list(result.values())


def plan_leads(text: str, source: str) -> list[dict]:
    """Candidate Tanke orders / alliance notices require Discord officer approval.

    OCR may misread sender labels; do not change live plans from OCR alone.
    """
    if source not in ('alliance_mail', 'alliance_notice', 'personal_message', 'chat'):
        return []
    if not isinstance(text, str):return []
    lines=[re.sub(r'\s+', ' ', x).strip() for x in text.splitlines() if x.strip()]
    lead=[]
    for idx,line in enumerate(lines):
        if not NOTICE.search(line):continue
        span=' '.join(lines[max(0,idx-1):min(len(lines),idx+3)])[:500]
        if source != 'alliance_notice' and not NAME.search(span):continue
        if len(span)<24:continue
        topic='bia' if re.search(r'\bBiA\b|brothers?\s+in\s+arms',span,re.I) else 'svs'
        digest=hashlib.sha256((topic+'|'+span.casefold()).encode()).hexdigest()[:32]
        lead.append({'id':'proposal_'+digest,'event':topic,'text':span,
                     'source':source,'status':'needs_review'})
    return lead[:4]
