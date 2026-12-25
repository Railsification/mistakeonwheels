# cogs/community/birthdays.py
from __future__ import annotations

from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from core import birthdays as store
from core.command_scope import bind_public_cog, public_guild_ids
from core.logger import log_cmd, warn
from core.settings import SettingsManager
from core.utils import ensure_deferred

__version__ = "1.0.0"

FEATURE_KEY = "birthday"
CHECK_EVERY_MINUTES = 5
MAX_LIST_LENGTH = 3900

MONTH_CHOICES = [
    app_commands.Choice(name=name, value=number)
    for number, name in enumerate(store.MONTHS, start=1)
]


def utc_today():
    return datetime.now(timezone.utc).date()


def _away(days: int) -> str:
    if days == 0:
        return "today 🎂"
    return "tomorrow" if days == 1 else f"in {days} days"


class BirthdaysCog(commands.Cog):
    HELP_META = {
        "title": "Birthdays",
        "summary": "Saves birthdays and posts a message on the day.",
        "details": (
            "Anyone can save, change or remove their own birthday. Admins can do it for other members. "
            "Messages go out at 00:00 UTC (game reset) in the channel set for the `birthday` feature. "
            "29 February is celebrated on 28 February when there is no leap day."
        ),
    }

    birthday = app_commands.Group(name="birthday", description="Save and look up birthdays")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.settings: SettingsManager = bot.settings

    async def cog_load(self) -> None:
        # Reading the feature once lists it in /council feature_channel_add.
        for guild_id in public_guild_ids(self.bot):
            self.settings.feature_channels(guild_id, FEATURE_KEY)
        self.announce_loop.start()

    async def cog_unload(self) -> None:
        self.announce_loop.cancel()

    # ---------- helpers ----------

    def _is_admin(self, interaction: discord.Interaction) -> bool:
        member = interaction.user
        if not isinstance(member, discord.Member):
            return False
        if member.guild_permissions.administrator:
            return True
        config = getattr(self.bot, "hot_config", {}) or {}
        role_names = set(config.get("admin_role_names") or [])
        return any(role.name in role_names for role in member.roles)

    def _channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        for channel_id in self.settings.feature_channels(guild.id, FEATURE_KEY):
            channel = guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                continue
            permissions = channel.permissions_for(guild.me)
            if permissions.view_channel and permissions.send_messages:
                return channel
        return None

    async def _reply(self, interaction: discord.Interaction, text: str) -> None:
        await interaction.followup.send(
            text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        warn(f"Birthday command failed: {error!r}")
        text = "❌ That didn't work and nothing was changed. Try again shortly."
        try:
            if interaction.response.is_done():
                await self._reply(interaction, text)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException as exc:
            warn(f"Could not report birthday command failure: {exc!r}")

    # ---------- commands ----------

    @birthday.command(name="set", description="Save a birthday")
    @app_commands.describe(
        day="Day of the month",
        month="Month",
        member="Someone else (admins only). Leave blank for yourself",
    )
    @app_commands.choices(month=MONTH_CHOICES)
    async def birthday_set(
        self,
        interaction: discord.Interaction,
        day: app_commands.Range[int, 1, 31],
        month: int,
        member: discord.Member | None = None,
    ):
        log_cmd("birthday set", interaction)
        if not await ensure_deferred(interaction, ephemeral=True):
            return
        target = member or interaction.user
        if target.id != interaction.user.id and not self._is_admin(interaction):
            await self._reply(interaction, "❌ Only admins can save someone else's birthday.")
            return
        if target.bot:
            await self._reply(interaction, "❌ Bots don't have birthdays.")
            return
        if not store.valid_day_month(day, month):
            await self._reply(
                interaction, f"❌ {store.MONTHS[month - 1]} doesn't have a day {day}. Nothing was saved."
            )
            return

        store.set_birthday(interaction.guild_id, target.id, day, month, target.display_name)
        text = f"✅ Saved: {target.mention} — **{store.format_day_month(day, month)}**"
        if self._channel(interaction.guild) is None:
            text += (
                "\n⚠️ No birthday channel is set for this server yet, so nothing will be posted on the day. "
                "An admin can set it with `/council feature_channel_add`, feature `birthday`."
            )
        await self._reply(interaction, text)

    @birthday.command(name="show", description="Look up someone's birthday")
    @app_commands.describe(member="Leave blank for yourself")
    async def birthday_show(
        self, interaction: discord.Interaction, member: discord.Member | None = None
    ):
        log_cmd("birthday show", interaction)
        if not await ensure_deferred(interaction, ephemeral=True):
            return
        target = member or interaction.user
        entry = store.get_birthday(interaction.guild_id, target.id)
        if entry is None:
            await self._reply(interaction, f"No birthday saved for {target.mention}.")
            return
        days = store.days_until(entry["day"], entry["month"], utc_today())
        await self._reply(
            interaction,
            f"🎂 {target.mention} — **{store.format_day_month(entry['day'], entry['month'])}** ({_away(days)})",
        )

    @birthday.command(name="list", description="List every saved birthday, soonest first")
    async def birthday_list(self, interaction: discord.Interaction):
        log_cmd("birthday list", interaction)
        if not await ensure_deferred(interaction, ephemeral=True):
            return
        rows = store.upcoming(interaction.guild_id, utc_today())
        if not rows:
            await self._reply(interaction, "No birthdays saved yet. Add one with `/birthday set`.")
            return

        pages: list[str] = [""]
        for days, user_id, entry in rows:
            line = f"**{store.format_day_month(entry['day'], entry['month'])}** — <@{user_id}> ({_away(days)})\n"
            if len(pages[-1]) + len(line) > MAX_LIST_LENGTH:
                pages.append("")
            pages[-1] += line
        for page in pages:
            await interaction.followup.send(
                embed=discord.Embed(
                    title="🎂 Birthdays", description=page, colour=discord.Colour.blurple()
                ),
                ephemeral=True,
            )

    @birthday.command(name="remove", description="Delete a saved birthday")
    @app_commands.describe(member="Someone else (admins only). Leave blank for yourself")
    async def birthday_remove(
        self, interaction: discord.Interaction, member: discord.User | None = None
    ):
        log_cmd("birthday remove", interaction)
        if not await ensure_deferred(interaction, ephemeral=True):
            return
        target = member or interaction.user
        if target.id != interaction.user.id and not self._is_admin(interaction):
            await self._reply(interaction, "❌ Only admins can remove someone else's birthday.")
            return
        if store.remove_birthday(interaction.guild_id, target.id):
            await self._reply(interaction, f"✅ Removed the birthday for {target.mention}.")
        else:
            await self._reply(interaction, f"No birthday saved for {target.mention}.")

    # ---------- announcements ----------

    async def _still_here(self, guild: discord.Guild, user_id: int) -> bool:
        if guild.get_member(user_id) is not None:
            return True
        try:
            await guild.fetch_member(user_id)
            return True
        except discord.NotFound:
            return False

    async def announce_guild(self, guild: discord.Guild) -> None:
        today = utc_today()
        due = store.due_today(guild.id, today)
        if not due:
            return
        channel = self._channel(guild)
        if channel is None:
            return  # Left unmarked: it still posts if a channel is set later today.
        here = [user_id for user_id in due if await self._still_here(guild, user_id)]
        if not here:
            return

        # Saved before posting so a restart in between cannot post it twice.
        store.mark_announced(guild.id, here, today)
        try:
            for start in range(0, len(here), 50):
                batch = here[start:start + 50]
                names = ", ".join(f"<@{user_id}>" for user_id in batch)
                await channel.send(
                    f"🎂 Happy birthday {names}! 🎉",
                    allowed_mentions=discord.AllowedMentions(
                        everyone=False, roles=False, users=[discord.Object(id=u) for u in batch]
                    ),
                )
        except discord.HTTPException:
            store.unmark_announced(guild.id, here[start:])
            raise

    @tasks.loop(minutes=CHECK_EVERY_MINUTES)
    async def announce_loop(self) -> None:
        for guild_id in public_guild_ids(self.bot):
            guild = self.bot.get_guild(guild_id)
            if guild is None:
                continue
            try:
                await self.announce_guild(guild)
            except Exception as exc:  # One server's problem must not stop the others.
                warn(f"Birthday post failed for guild {guild_id}: {exc!r}")

    @announce_loop.before_loop
    async def _before_announce(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    cog = BirthdaysCog(bot)
    bind_public_cog(cog, bot, include_admin=True)
    await bot.add_cog(cog)
