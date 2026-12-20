# tools/ron_burgundy/calibration.py
from __future__ import annotations

__version__ = "1.5.0"

from datetime import datetime, timezone

# Intentional whitelist: no purchases, claims, deleting messages, or chat Send.
BUTTONS = {
    "world_toggle": ("City → World Map", "city"),
    "chat_preview": ("World Map → Chat", "world"),
    "events_button": ("World Map → Events", "world"),
    "calendar_tab": ("Events → Calendar tab", "events"),
    "utc_clock": ("World Map → Task List", "world"),
    "mail_button": ("World Map → Mail", "world"),
    "alliance_mail_tab": ("Mail → Alliance tab", "mail"),
    "system_mail_tab": ("Mail → System tab", "mail"),
    "alliance_button": ("World/City → Alliance", "world"),
    "help_all_button": ("Alliance Help page → Help All (fallback when the green button is not auto-detected)", "help"),
    "alliance_help_button": ("Alliance menu → Help (reopens Help All page)", "alliance"),
    "foundry_entry": ("Events → Foundry Battle", "events"),
    "foundry_registration": ("Foundry → Registrations", "other"),
    "canyon_entry": ("Events → Canyon Clash", "events"),
    "canyon_registration": ("Canyon → Registrations", "other"),
    "event_detail": ("Calendar → Event details (moving event; automatic detection)", "calendar"),
    "alliance_notice": ("Chat → Alliance Notice", "chat"),
    "alliance_chat": ("Alliance Notice → Chat", "alliance_notice"),
}

ROUTES = {
    "calendar.open": "World Map → Calendar",
    "calendar.return": "Calendar → Alliance Chat",
    "calendar.scroll.steps": "Calendar scrolling",
    "task_list.open": "World Map → Task List",
    "task_list.return": "Task List → Alliance Chat",
    "mail.open": "World Map → Mail",
    "mail.return": "Mail → Alliance Chat",
    "chat.recover": "Any recognised screen → Chat",
    "help.open": "Chat → World Map",
    "help.return": "World Map → Chat",
    "foundry.open": "World Map → Foundry registrations",
    "foundry.return": "Foundry → Alliance Chat",
    "canyon.open": "World Map → Canyon registrations (template)",
    "canyon.return": "Canyon → Alliance Chat (template)",
    "notice.open": "Chat → Alliance Notice",
    "notice.return": "Alliance Notice → Chat",
    "personal.open": "Chat → private message from Tanke",
    "personal.return": "Private message → Chat",
}


def validate_rectangle(rect: list, image_size: tuple[int, int]) -> list[int]:
    if not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
        raise ValueError("Highlight a rectangular button area")
    x, y, width, height = rect
    iw, ih = image_size
    if min(x, y) < 0 or min(width, height) < 12 or x + width > iw or y + height > ih:
        raise ValueError("Highlight must be at least 12 pixels and inside the tablet screen")
    return rect


def save_button(conf: dict, name: str, rect: list[int], size: tuple[int, int]) -> dict:
    if name not in BUTTONS:
        raise ValueError("Unknown button name")
    validate_rectangle(rect, size)
    w, h = size
    entry = {
        "rect": [round(rect[0] / w, 6), round(rect[1] / h, 6),
                 round(rect[2] / w, 6), round(rect[3] / h, 6)],
        "screen_size": [w, h],
        "saved_utc": datetime.now(timezone.utc).isoformat(),
    }
    conf.setdefault("calibration", {}).setdefault("buttons", {})[name] = entry
    return entry


def button_center(conf: dict, name: str, size: tuple[int, int]) -> list[int]:
    if name not in BUTTONS:
        raise ValueError("Unknown button name")
    data = conf.get("calibration", {}).get("buttons", {}).get(name)
    if not isinstance(data, dict):
        raise ValueError(f"Button {name} has not been taught yet")
    rect = data.get("rect")
    if not isinstance(rect, list) or len(rect) != 4 or any(
        not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in rect
    ) or rect[0] + rect[2] > 1.000002 or rect[1] + rect[3] > 1.000002:
        raise ValueError("Invalid saved calibration")
    width, height = size
    return [min(width - 1, round(width * (rect[0] + rect[2] / 2))),
            min(height - 1, round(height * (rect[1] + rect[3] / 2)))]


def button_point(conf: dict, name: str, size: tuple[int, int]) -> list[int]:
    """A random point inside the middle 70% of a taught button, so taps never repeat."""
    import random
    cx, cy = button_center(conf, name, size)
    rect = conf["calibration"]["buttons"][name]["rect"]
    half_w = max(0, round(size[0] * rect[2] * .35))
    half_h = max(0, round(size[1] * rect[3] * .35))
    return [min(size[0] - 1, max(0, cx + random.randint(-half_w, half_w))),
            min(size[1] - 1, max(0, cy + random.randint(-half_h, half_h)))]


def resolve_target(conf: dict, name: str, size: tuple[int, int]) -> list[int]:
    return button_point(conf, name, size)


def validate_route(name: str, steps: list, conf: dict) -> list:
    if name not in ROUTES:
        raise ValueError("Unknown route")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 30:
        raise ValueError("Record between 1 and 30 actions")
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("Invalid step")
        kind_count = sum(("target" in step, step.get("back") is True, "swipe" in step, "event_tab" in step))
        if kind_count != 1:
            raise ValueError("Each action needs one target, back or swipe")
        if "event_tab" in step and step["event_tab"] not in ("calendar", "foundry", "canyon"):
            raise ValueError("Invalid event tab")
        if "target" in step:
            name_of_button = step["target"]
            if name_of_button not in BUTTONS or name_of_button not in conf.get("calibration", {}).get("buttons", {}):
                raise ValueError(f"Uncalibrated route button: {name_of_button}")
        if "swipe" in step:
            swipe = step["swipe"]
            if not isinstance(swipe, list) or len(swipe) != 4 or any(type(v) is not int or v < 0 for v in swipe):
                raise ValueError("Invalid swipe")
        if not isinstance(step.get("wait", .4), (int, float)) or not 0 <= step.get("wait", .4) <= 15:
            raise ValueError("Invalid action delay")
    return steps


def add_icon(conf: dict, name: str, rect: list[int], size: tuple[int, int]) -> dict:
    name = name.strip() if isinstance(name, str) else ""
    if not 2 <= len(name) <= 60 or any(c in name for c in "<>/\\"):
        raise ValueError("Use a short event name without path characters")
    validate_rectangle(rect, size)
    icons = conf.setdefault("calibration", {}).setdefault("calendar_icons", {})
    if name not in icons and len(icons) >= 80:
        raise ValueError("Maximum 80 event icons")
    w, h = size
    icons[name] = {"rect": [round(rect[0] / w, 6), round(rect[1] / h, 6),
                           round(rect[2] / w, 6), round(rect[3] / h, 6)],
                   "saved_utc": datetime.now(timezone.utc).isoformat(),
                   "confirmed": False}
    return icons[name]
