# tools/ron_burgundy/modules/mail.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('mail', 'Alliance and System Mail', 'mail', 'hourly', implemented=True, needs_game_validation=False)


def capture(session):
    """Capture through the verified shared navigation engine."""
    return session.mail()
