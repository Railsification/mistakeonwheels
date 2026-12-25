# core/birthdays.py
"""Birthday storage and date rules, kept free of Discord so it can be tested alone.

Saved per server in data/guilds/<guild_id>/birthdays.json:
    {"birthdays": {"<user_id>": {"day": 7, "month": 3, "name": "Astra"}},
     "announced": {"<user_id>": "2027-03-07"},
     "seeded": ["<BIRTHDAY_SEED entry already loaded>"]}
"""
from __future__ import annotations

import calendar
from datetime import date
from typing import Any

from .storage import guild_json_path, load_guild_json, save_guild_json

__version__ = "1.1.0"

BIRTHDAYS_FILENAME = "birthdays.json"
MONTHS = tuple(calendar.month_name)[1:]


class BirthdayStorageError(RuntimeError):
    """The saved file exists but cannot be read, so it must not be overwritten."""


def valid_day_month(day: int, month: int) -> bool:
    # 2024 is a leap year, so 29 February is accepted.
    return 1 <= month <= 12 and 1 <= day <= calendar.monthrange(2024, month)[1]


def format_day_month(day: int, month: int) -> str:
    return f"{day} {MONTHS[month - 1]}"


def date_in_year(day: int, month: int, year: int) -> date:
    """29 February is celebrated on 28 February in other years."""
    if (day, month) == (29, 2) and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, month, day)


def days_until(day: int, month: int, today: date) -> int:
    upcoming = date_in_year(day, month, today.year)
    if upcoming < today:
        upcoming = date_in_year(day, month, today.year + 1)
    return (upcoming - today).days


def parse_seed(raw: str) -> list[tuple[str, int, int]]:
    """Read "<user id or name>=<day>/<month>; ..." and skip entries that make no sense."""
    entries = []
    for part in (raw or "").split(";"):
        who, _, when = part.rpartition("=")
        day, _, month = when.partition("/")
        who = who.strip()
        if not who or not day.strip().isdigit() or not month.strip().isdigit():
            continue
        if valid_day_month(int(day), int(month)):
            entries.append((who, int(day), int(month)))
    return entries


def apply_seed(guild_id: int, who: str, user_id: int, day: int, month: int, name: str) -> bool:
    """Load one starting entry, once. Never replaces a saved date or restores a removed one."""
    data = load_birthdays(guild_id)
    if who in data["seeded"]:
        return False
    data["seeded"].append(who)
    added = str(user_id) not in data["birthdays"]
    if added:
        data["birthdays"][str(user_id)] = {"day": day, "month": month, "name": name}
    save_guild_json(guild_id, BIRTHDAYS_FILENAME, data)
    return added


def load_birthdays(guild_id: int) -> dict[str, dict[str, Any]]:
    raw = load_guild_json(guild_id, BIRTHDAYS_FILENAME, None)
    if raw is None and guild_json_path(guild_id, BIRTHDAYS_FILENAME).exists():
        raise BirthdayStorageError("The saved birthday file could not be read.")
    raw = raw if isinstance(raw, dict) else {}
    people = raw.get("birthdays")
    announced = raw.get("announced")
    seeded = raw.get("seeded")
    return {
        "birthdays": people if isinstance(people, dict) else {},
        "announced": announced if isinstance(announced, dict) else {},
        "seeded": seeded if isinstance(seeded, list) else [],
    }


def set_birthday(guild_id: int, user_id: int, day: int, month: int, name: str) -> None:
    if not valid_day_month(day, month):
        raise ValueError("That date does not exist.")
    data = load_birthdays(guild_id)
    key = str(user_id)
    old = data["birthdays"].get(key)
    if old and (old["day"], old["month"]) != (day, month):
        # A corrected date must still be announced this year.
        data["announced"].pop(key, None)
    data["birthdays"][key] = {"day": day, "month": month, "name": name}
    save_guild_json(guild_id, BIRTHDAYS_FILENAME, data)


def get_birthday(guild_id: int, user_id: int) -> dict[str, Any] | None:
    return load_birthdays(guild_id)["birthdays"].get(str(user_id))


def remove_birthday(guild_id: int, user_id: int) -> bool:
    data = load_birthdays(guild_id)
    removed = data["birthdays"].pop(str(user_id), None)
    if removed is None:
        return False
    data["announced"].pop(str(user_id), None)
    save_guild_json(guild_id, BIRTHDAYS_FILENAME, data)
    return True


def upcoming(guild_id: int, today: date) -> list[tuple[int, int, dict[str, Any]]]:
    """Return (days away, user id, entry), soonest first."""
    rows = [
        (days_until(entry["day"], entry["month"], today), int(user_id), entry)
        for user_id, entry in load_birthdays(guild_id)["birthdays"].items()
    ]
    return sorted(rows, key=lambda row: (row[0], str(row[2].get("name", "")).lower()))


def due_today(guild_id: int, today: date) -> list[int]:
    data = load_birthdays(guild_id)
    return [
        int(user_id)
        for user_id, entry in data["birthdays"].items()
        if days_until(entry["day"], entry["month"], today) == 0
        and data["announced"].get(user_id) != today.isoformat()
    ]


def mark_announced(guild_id: int, user_ids: list[int], today: date) -> None:
    data = load_birthdays(guild_id)
    for user_id in user_ids:
        if str(user_id) in data["birthdays"]:
            data["announced"][str(user_id)] = today.isoformat()
    save_guild_json(guild_id, BIRTHDAYS_FILENAME, data)


def unmark_announced(guild_id: int, user_ids: list[int]) -> None:
    data = load_birthdays(guild_id)
    for user_id in user_ids:
        data["announced"].pop(str(user_id), None)
    save_guild_json(guild_id, BIRTHDAYS_FILENAME, data)
