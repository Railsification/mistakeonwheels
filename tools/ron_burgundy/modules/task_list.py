# tools/ron_burgundy/modules/task_list.py
from __future__ import annotations

__version__ = "1.0.0"

from features import Feature

FEATURE = Feature('task_list', 'Alliance Task List', 'task_list', 'daily', implemented=True, needs_game_validation=False)


def capture(session):
    """Capture through the verified shared navigation engine."""
    return session.task_list()
