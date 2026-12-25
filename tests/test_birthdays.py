# tests/test_birthdays.py
"""Offline tests for birthdays. Cog tests need discord.py and are skipped without it."""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

__version__ = "1.1.0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    import colorama  # noqa: F401
    import discord
    # Other test files may install stand-ins under these names.
    HAVE_DISCORD = hasattr(discord, "__version__") and hasattr(discord, "AllowedMentions")
except ImportError:
    HAVE_DISCORD = False

GUILD = 10


def _load_store():
    """Load core.birthdays, standing in for discord/colorama only while importing."""
    fakes = {name: mock.MagicMock() for name in ("discord", "colorama") if name not in sys.modules}
    if not fakes:
        from core import birthdays, storage
        return birthdays, storage
    # patch.dict also drops the core modules built on stand-ins afterwards.
    with mock.patch.dict(sys.modules, fakes):
        from core import birthdays, storage
    return birthdays, storage


store, storage = _load_store()


class TempData(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for name, path in (("DATA_DIR", root), ("GUILDS_DIR", root / "guilds"), ("GLOBAL_DIR", root / "global")):
            patcher = mock.patch.object(storage, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)


class DateRules(unittest.TestCase):
    def test_valid_dates(self):
        self.assertTrue(store.valid_day_month(29, 2))
        for day, month in ((30, 2), (31, 4), (0, 1), (1, 13), (1, 0)):
            self.assertFalse(store.valid_day_month(day, month))

    def test_days_until_wraps_year(self):
        self.assertEqual(store.days_until(1, 1, date(2026, 12, 31)), 1)
        self.assertEqual(store.days_until(25, 12, date(2026, 12, 25)), 0)
        self.assertEqual(store.days_until(24, 12, date(2026, 12, 25)), 364)

    def test_leap_day(self):
        self.assertEqual(store.days_until(29, 2, date(2027, 2, 28)), 0)
        self.assertEqual(store.days_until(29, 2, date(2028, 2, 28)), 1)
        self.assertEqual(store.days_until(29, 2, date(2028, 2, 29)), 0)


class Storage(TempData):
    def test_saved_per_guild_and_removed(self):
        store.set_birthday(GUILD, 1, 7, 3, "Astra")
        self.assertEqual(store.get_birthday(GUILD, 1)["month"], 3)
        self.assertIsNone(store.get_birthday(99, 1))
        self.assertTrue(store.remove_birthday(GUILD, 1))
        self.assertFalse(store.remove_birthday(GUILD, 1))

    def test_bad_date_not_saved(self):
        with self.assertRaises(ValueError):
            store.set_birthday(GUILD, 1, 31, 4, "x")
        self.assertIsNone(store.get_birthday(GUILD, 1))

    def test_due_once_per_year(self):
        store.set_birthday(GUILD, 1, 7, 3, "Astra")
        day = date(2027, 3, 7)
        self.assertEqual(store.due_today(GUILD, date(2027, 3, 6)), [])
        self.assertEqual(store.due_today(GUILD, day), [1])
        store.mark_announced(GUILD, [1], day)
        self.assertEqual(store.due_today(GUILD, day), [])
        store.set_birthday(GUILD, 1, 7, 3, "Renamed")  # same date: no second post
        self.assertEqual(store.due_today(GUILD, day), [])
        self.assertEqual(store.due_today(GUILD, date(2028, 3, 7)), [1])

    def test_unreadable_file_is_never_overwritten(self):
        path = storage.guild_json_path(GUILD, store.BIRTHDAYS_FILENAME)
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(store.BirthdayStorageError):
            store.set_birthday(GUILD, 1, 7, 3, "Astra")
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_seed_parsing(self):
        self.assertEqual(
            store.parse_seed(" 5=7/3 ;Some One=29/2;bad;x=31/4;=1/1;y=a/b;"),
            [("5", 7, 3), ("Some One", 29, 2)],
        )
        self.assertEqual(store.parse_seed(""), [])

    def test_seed_never_overrides_or_restores(self):
        store.set_birthday(GUILD, 1, 7, 3, "Own")
        self.assertFalse(store.apply_seed(GUILD, "a", 1, 1, 1, "Seed"))
        self.assertEqual(store.get_birthday(GUILD, 1)["month"], 3)
        self.assertTrue(store.apply_seed(GUILD, "b", 2, 1, 1, "Seed"))
        store.remove_birthday(GUILD, 2)
        self.assertFalse(store.apply_seed(GUILD, "b", 2, 1, 1, "Seed"))
        self.assertIsNone(store.get_birthday(GUILD, 2))

    def test_upcoming_order(self):
        store.set_birthday(GUILD, 1, 1, 1, "Jan")
        store.set_birthday(GUILD, 2, 26, 12, "Dec")
        self.assertEqual([r[1] for r in store.upcoming(GUILD, date(2026, 12, 25))], [2, 1])


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class Cog(TempData, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from cogs.community import birthdays as module
        from core.settings import SettingsManager
        from discord.ext import commands

        self.module = module
        config = {"admin_guild_id": GUILD, "public_guild_ids": [20], "all_guild_ids": [GUILD, 20],
                  "admin_role_names": ["Council"]}
        self.bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        self.bot.hot_config = config
        self.bot.settings = SettingsManager(config)
        with mock.patch("discord.ext.tasks.Loop.start"):
            await module.setup(self.bot)
        self.cog = self.bot.get_cog("BirthdaysCog")
        self.addAsyncCleanup(self.bot.close)

    def interaction(self, user_id=1, admin=False, council=False):
        user = mock.MagicMock(spec=discord.Member)
        user.id, user.bot, user.mention, user.display_name = user_id, False, f"<@{user_id}>", "N"
        user.guild_permissions = discord.Permissions(administrator=admin)
        user.roles = [types.SimpleNamespace(name="Council")] if council else []
        inter = mock.MagicMock()
        inter.user, inter.guild_id = user, GUILD
        inter.response.is_done = lambda: False
        inter.response.defer = mock.AsyncMock()
        inter.followup.send = mock.AsyncMock()
        inter.guild = self.guild()[0]
        return inter

    def guild(self):
        channel = mock.MagicMock(spec=discord.TextChannel)
        channel.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True)
        channel.send = mock.AsyncMock()
        guild = mock.MagicMock()
        guild.id = GUILD
        guild.get_channel = lambda cid: channel if cid == 55 else None
        return guild, channel

    async def run_set(self, inter, day, month, member=None):
        await self.module.BirthdaysCog.birthday_set.callback(self.cog, inter, day, month, member)
        return inter.followup.send.await_args.args[0]

    async def test_registered_in_every_server_and_listed_as_feature(self):
        group = self.bot.tree.get_command("birthday", guild=discord.Object(id=20))
        self.assertEqual(group._guild_ids, {GUILD, 20})
        self.assertEqual({c.name for c in group.commands}, {"set", "show", "list", "remove"})
        self.assertIn("birthday", self.bot.settings.feature_keys())
        group.to_dict(self.bot.tree)

    async def test_set_permissions_and_bad_date(self):
        other = self.interaction(2).user
        self.assertIn("Only admins", await self.run_set(self.interaction(1), 7, 3, other))
        self.assertIsNone(store.get_birthday(GUILD, 2))
        self.assertIn("Saved", await self.run_set(self.interaction(1, council=True), 7, 3, other))
        self.assertIn("Saved", await self.run_set(self.interaction(1, admin=True), 8, 3, other))
        self.assertEqual(store.get_birthday(GUILD, 2)["day"], 8)
        self.assertIn("Nothing was saved", await self.run_set(self.interaction(1), 30, 2))
        self.assertIsNone(store.get_birthday(GUILD, 1))

    async def test_warns_only_without_channel(self):
        self.assertIn("No birthday channel", await self.run_set(self.interaction(1), 7, 3))
        self.bot.settings.add_feature_channel(GUILD, "birthday", 55)
        self.assertNotIn("No birthday channel", await self.run_set(self.interaction(1), 7, 3))

    async def test_announces_once_and_after_restart(self):
        today = self.module.utc_today()
        store.set_birthday(GUILD, 1, today.day, today.month, "Astra")
        guild, channel = self.guild()
        await self.cog.announce_guild(guild)
        channel.send.assert_not_awaited()  # no channel yet, still due
        self.bot.settings.add_feature_channel(GUILD, "birthday", 55)
        await self.cog.announce_guild(guild)
        await self.module.BirthdaysCog(self.bot).announce_guild(guild)  # fresh cog, as after a restart
        channel.send.assert_awaited_once()
        self.assertIn("<@1>", channel.send.await_args.args[0])

    async def test_failed_post_is_retried(self):
        today = self.module.utc_today()
        store.set_birthday(GUILD, 1, today.day, today.month, "Astra")
        self.bot.settings.add_feature_channel(GUILD, "birthday", 55)
        guild, channel = self.guild()
        channel.send.side_effect = discord.HTTPException(mock.MagicMock(status=500, reason="x"), "x")
        with self.assertRaises(discord.HTTPException):
            await self.cog.announce_guild(guild)
        self.assertEqual(store.due_today(GUILD, today), [1])

    async def test_departed_member_skipped(self):
        today = self.module.utc_today()
        store.set_birthday(GUILD, 1, today.day, today.month, "Astra")
        self.bot.settings.add_feature_channel(GUILD, "birthday", 55)
        guild, channel = self.guild()
        guild.get_member.return_value = None
        guild.fetch_member = mock.AsyncMock(
            side_effect=discord.NotFound(mock.MagicMock(status=404, reason="x"), "x"))
        await self.cog.announce_guild(guild)
        channel.send.assert_not_awaited()

    async def test_seed_matches_members(self):
        def person(uid, name):
            return types.SimpleNamespace(id=uid, name=name, global_name=None, display_name=name, bot=False)

        people = [person(1, "Neeko *"), person(2, "Sam A"), person(3, "Sam B"), person(4, "Four")]
        guild = types.SimpleNamespace(
            name="G", members=people, get_member=lambda uid: next((p for p in people if p.id == uid), None))
        self.bot.get_guild = lambda gid: guild if gid == GUILD else None
        with mock.patch.dict("os.environ", {"BIRTHDAY_SEED": "neeko=7/3;sam=1/1;4=2/2;99=3/3"}):
            self.cog.load_seed()
        self.assertEqual(set(store.load_birthdays(GUILD)["birthdays"]), {"1", "4"})

    async def test_list_and_remove(self):
        store.set_birthday(GUILD, 1, 7, 3, "Astra")
        inter = self.interaction(1)
        await self.module.BirthdaysCog.birthday_list.callback(self.cog, inter)
        self.assertIn("7 March", inter.followup.send.await_args.kwargs["embed"].description)
        await self.module.BirthdaysCog.birthday_remove.callback(self.cog, inter, None)
        self.assertIsNone(store.get_birthday(GUILD, 1))


if __name__ == "__main__":
    unittest.main()
