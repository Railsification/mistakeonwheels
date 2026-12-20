# tools/ron_burgundy/modules/calendar.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('calendar', 'Event Calendar', 'calendar', 'daily', implemented=True, needs_game_validation=False)


def capture(session):
    """Capture through the verified shared navigation engine."""
    return session.calendar()
