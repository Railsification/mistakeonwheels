# tests/test_ron_burgundy_cog.py
from __future__ import annotations

__version__ = '1.6.7'

"""Offline tests for cogs/wos/ron_burgundy.py (HotBot side of Ron Burgundy).

Run from the repository root:  python -m unittest discover -s tests -v

If discord.py / aiohttp / colorama are installed they are used. Otherwise small
stand-ins are installed so the cog's own logic (multi-guild fan-out, shared
tablet queue, Help All control, prefix commands) can still be exercised.
These are logic tests only; they do NOT prove behaviour on a live Discord server.
"""

import asyncio
import json
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install_stubs():
    try:
        import discord  # noqa: F401
        import aiohttp  # noqa: F401
        import colorama  # noqa: F401
        return
    except ImportError:
        pass

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    class Forbidden(Exception):
        pass

    class HTTPException(Exception):
        pass

    class Plain:
        def __init__(self, *a, **k):
            self.__dict__.update(k)

    class AllowedMentions:
        @staticmethod
        def none():
            return 'none'

    def escape_mentions(text):
        return str(text).replace('@', '@​')

    class Command:
        def __init__(self, callback, **kw):
            self.callback = callback
            self.kw = kw
            self.name = kw.get('name', callback.__name__)

        def command(self, **kw):
            return lambda f: Command(f, **kw)

        def group(self, **kw):
            return lambda f: Command(f, **kw)

    def group(**kw):
        return lambda f: Command(f, **kw)

    def guild_only():
        return lambda f: f

    class Cog:
        @classmethod
        def listener(cls, name=None):
            return lambda f: f

        def get_app_commands(self):
            return []

    class AppGroup:
        def __init__(self, name='', description=''):
            self.name = name

        def command(self, **kw):
            return lambda f: f

    class Choice:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, name='', value=''):
            self.name, self.value = name, value

    class RangeMeta:
        def __getitem__(self, item):
            return int

    def passthrough(*a, **k):
        return lambda f: f

    discord = mod('discord', Forbidden=Forbidden, HTTPException=HTTPException,
                  AllowedMentions=AllowedMentions, Interaction=Plain, Member=Plain,
                  TextChannel=Plain, Thread=Plain, DMChannel=Plain, Message=Plain,
                  User=Plain, Object=Plain, utils=types.SimpleNamespace(escape_mentions=escape_mentions))
    app_commands = mod('discord.app_commands', Group=AppGroup, Choice=Choice, Range=RangeMeta(),
                       command=passthrough, choices=passthrough, describe=passthrough)
    ext = mod('discord.ext')
    commands = mod('discord.ext.commands', Cog=Cog, Bot=Plain, Context=Plain, group=group,
                   guild_only=guild_only)
    discord.app_commands, discord.ext = app_commands, ext
    ext.commands = commands

    class Application:
        def __init__(self, **k):
            pass

        def add_routes(self, routes):
            pass

    class HTTPErr(Exception):
        def __init__(self, text=''):
            super().__init__(text)

    web = mod('aiohttp.web', Application=Application, json_response=lambda obj, **k: obj,
              get=lambda *a: None, post=lambda *a: None, AppRunner=Plain, TCPSite=Plain,
              HTTPUnauthorized=HTTPErr, HTTPBadRequest=HTTPErr, HTTPServiceUnavailable=HTTPErr)
    mod('aiohttp', web=web)
    mod('colorama', init=lambda **k: None, Fore=types.SimpleNamespace(GREEN='', YELLOW='', RED='', CYAN=''),
        Style=types.SimpleNamespace(RESET_ALL=''))


_install_stubs()
_TMP = tempfile.TemporaryDirectory()
os.chdir(_TMP.name)  # core.utils uses a relative data/ directory
sys.path.insert(0, str(ROOT))
from cogs.wos import ron_burgundy as ron  # noqa: E402


class FakeSettings:
    def __init__(self, channels):
        self.channels = channels

    def feature_channels(self, guild_id, feature):
        return list(self.channels.get(guild_id, [])) if feature == 'ron' else []


def make_channel(cid, guild_id):
    from unittest import mock
    channel = mock.MagicMock(spec=ron.discord.TextChannel)
    channel.id, channel.sent = cid, []
    channel.guild = types.SimpleNamespace(id=guild_id, me=None)
    channel.permissions_for = lambda member: types.SimpleNamespace(send_messages=True)

    async def send(message, **kwargs):
        channel.sent.append(message)
    channel.send = send
    return channel


class FakeBot:
    def __init__(self, guild_channels):
        self.hot_config = {'all_guild_ids': list(guild_channels), 'admin_guild_id': next(iter(guild_channels))}
        self.settings = FakeSettings({g: [g * 10] for g in guild_channels})
        self.channels = {g * 10: make_channel(g * 10, g) for g in guild_channels}

    def get_channel(self, cid):
        return self.channels.get(cid)

    async def fetch_channel(self, cid):
        return self.channels[cid]


class FakeRequest:
    def __init__(self, payload=None, query=None):
        self._payload = payload
        self.query = query or {}
        self.headers = {'Authorization': 'Bearer secret'}

    async def json(self):
        return self._payload


class FakeCtx:
    def __init__(self, guild_id, manager=True):
        from unittest import mock
        self.sent, self.dms = [], []
        self.guild = types.SimpleNamespace(id=guild_id)
        self.author = mock.MagicMock(spec=ron.discord.Member)
        self.author.guild_permissions = types.SimpleNamespace(manage_guild=manager, administrator=False)
        self.author.id = 777
        ctx = self

        async def author_send(text, **k):
            ctx.dms.append(text)
        self.author.send = author_send

    async def send(self, text, **kwargs):
        self.sent.append(text)


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def body(response):
    """aiohttp's real json_response wraps JSON text; the stand-in returns the dict."""
    return json.loads(response.text) if hasattr(response, 'text') else response


def stamp(minutes_ago=0):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def chat_item(ident, text, minutes_ago=0):
    return {'id': ident, 'kind': 'chat',
            'data': {'text': text, 'source': 'alliance_chat', 'observed_utc': stamp(minutes_ago)}}


class RonCogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        for name in list(sys.modules):
            if name == 'core.utils' or name == 'core.storage':
                sys.modules.pop(name)
        os.environ['RON_BRIDGE_SECRET'] = 'secret'
        os.environ['PORT'] = '0'
        import importlib
        import core.utils, core.storage
        importlib.reload(core.utils)
        importlib.reload(core.storage)
        importlib.reload(ron)
        self.bot = FakeBot({111: None, 222: None})
        self.cog = ron.RonBurgundyCog(self.bot)
        self._pin_ticks()

    def _pin_ticks(self):
        # Ticks the cog runs by itself (after a sync) use the real clock; pin them to midday UTC so
        # the 23:45 UTC "Before reset" message cannot fire in the middle of unrelated tests.
        for name in ('_daily_reset_tick', '_tyrant_likes_tick'):
            real = getattr(self.cog, name)

            def pinned(now=None, _real=real):
                return _real(now or datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0))
            setattr(self.cog, name, pinned)

    def tearDown(self):
        os.chdir(_TMP.name)
        self.tmp.cleanup()

    def sync(self, *items):
        return body(run(self.cog.sync(FakeRequest({'updates': list(items)}))))

    def jobs(self, kind=None):
        out = []
        for gid in (111, 222):
            out += [j for j in self.cog._read(gid)['jobs'] if kind in (None, j.get('kind'))]
        return out

    # ---- primary-server limits removed -------------------------------------------------
    def test_chat_and_capabilities_reach_every_configured_guild(self):
        caps = {'id': 'caps_0000000001', 'kind': 'capabilities',
                'data': {'chat_capture_enabled': True, 'chat_send_calibrated': True,
                         'monitor_enabled': True, 'healer_enabled': False, 'healer_calibrated': False}}
        reply = self.sync(caps, chat_item('chat_00000000001', 'Rally at the fortress at 20 UTC'))
        self.assertEqual(sorted(reply['ack']), ['caps_0000000001', 'chat_00000000001'])
        for gid in (111, 222):
            b = self.cog._read(gid)
            self.assertTrue(b['bridge_capabilities']['chat_send_calibrated'])
            self.assertEqual(len(b['chat_messages']), 1)
            self.assertEqual(len([d for d in b['deliveries'].values() if d['title'] == 'Alliance Chat']), 0)
        # Alliance Chat is read, never copied into Discord.
        self.assertEqual(self.bot.channels[1110].sent, [])
        self.assertEqual(self.bot.channels[2220].sent, [])

    def test_chat_send_works_in_a_non_primary_guild_and_is_shared(self):
        msg = run(self.cog._queue_chat_message(222, 'Hello alliance!'))
        self.assertIn('Queued', msg)
        self.assertEqual(len(self.jobs('chat_send')), 1)
        again = run(self.cog._queue_chat_message(111, 'Second message'))
        self.assertIn('already waiting', again)  # one tablet for every guild
        self.assertEqual(len(self.jobs('chat_send')), 1)

    def test_unsent_message_expires_instead_of_blocking_forever(self):
        run(self.cog._queue_chat_message(111, 'Hello'))
        b = self.cog._read(111)
        b['jobs'][-1]['expires_utc'] = stamp(1)
        self.cog._save(b, 111)
        self.assertIn('Queued', run(self.cog._queue_chat_message(222, 'Try again')))
        states = [j['state'] for j in self.jobs('chat_send')]
        self.assertEqual(sorted(states), ['failed', 'queued'])

    def test_discord_text_is_made_typeable_or_refused(self):
        self.assertEqual(ron.wos_chat_text('Don’t forget — rally!\nnow'), 'Dont forget - rally! now')
        self.assertIsNone(ron.wos_chat_text('emoji \U0001F600'))
        self.assertIsNone(ron.wos_chat_text('x' * 181))
        self.assertIn('Use 1-180', run(self.cog._queue_chat_message(111, 'bad \U0001F600')))
        self.assertEqual(self.jobs('chat_send'), [])

    def test_in_game_command_queues_one_reply_across_guilds(self):
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': True}})
        self.sync(chat_item('chat_00000000002', '!ron status'))
        replies = self.jobs('chat_send')
        self.assertEqual(len(replies), 1)
        self.assertTrue(ron.CHAT_TEXT.fullmatch(replies[0]['text']))
        # a second reading of the same command within ten minutes is silent
        self.sync(chat_item('chat_00000000003', '!ron status'))
        self.assertEqual(len(self.jobs('chat_send')), 1)

    def test_no_reply_is_queued_when_tablet_cannot_send(self):
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': False}})
        self.sync(chat_item('chat_00000000002', '!ron status'))
        self.assertEqual(self.jobs('chat_send'), [])

    def test_stale_chat_is_acknowledged_but_never_acted_on(self):
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        reply = self.sync(chat_item('chat_00000000009', '!ron status', minutes_ago=30))
        self.assertEqual(reply['ack'], ['chat_00000000009'])
        self.assertEqual(self.jobs('chat_send'), [])
        self.assertEqual(self.bot.channels[1110].sent, [])

    def daily_item(self, ident, title, reset, summary='Check before reset.'):
        return {'id': ident, 'kind': 'notification', 'data': {
            'title': title, 'rule_source': 'daily routine', 'action_required': True,
            'summary': summary, 'deadline_utc': reset.isoformat()}}

    def pi_daily(self, fake_now, *items):
        real = ron.daily_reset_day
        ron.daily_reset_day = lambda kind, data, now=None: real(kind, data, fake_now)
        try:
            self.sync(*items)
        finally:
            ron.daily_reset_day = real

    def test_daily_message_posts_at_the_set_time_without_waiting(self):
        fake_now = datetime.now(timezone.utc).replace(hour=23, minute=44, second=0, microsecond=0)
        reset = fake_now.replace(hour=0, minute=0) + timedelta(days=1)
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        self.pi_daily(fake_now, self.daily_item('stamina_000000001', 'Stamina', reset))
        self.assertEqual(self.bot.channels[1110].sent, [])  # Pi notice never posts on its own
        run(self.cog._daily_reset_tick(fake_now))
        self.assertEqual(self.bot.channels[1110].sent, [])  # before 23:45
        run(self.cog._daily_reset_tick(fake_now + timedelta(minutes=1)))
        for cid in (1110, 2220):
            self.assertEqual(self.bot.channels[cid].sent, [
                '**Before reset**\n• Collect your Stamina and Intel rewards\n• Use your Arena attempts'])
        chat = self.jobs('chat_send')
        self.assertEqual([j['text'] for j in chat],
                         ['@all Before reset: collect your Stamina and Intel, and use your Arena attempts.'])
        self.assertEqual(chat[0]['expires_utc'], reset.isoformat())
        # a late Pi notice and a restart change nothing
        self.pi_daily(fake_now, self.daily_item('arena_0000000001', 'Arena', reset))
        self.cog = ron.RonBurgundyCog(self.bot)
        self._pin_ticks()
        run(self.cog._daily_reset_tick(fake_now + timedelta(minutes=5)))
        self.assertEqual(len(self.bot.channels[1110].sent), 1)
        self.assertEqual(len(self.jobs('chat_send')), 1)

    def test_stores_and_events_ending_at_reset_are_listed_and_get_their_own_chat_line(self):
        fake_now = datetime.now(timezone.utc).replace(hour=23, minute=45, second=0, microsecond=0)
        reset = fake_now.replace(hour=0, minute=0) + timedelta(days=1)
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        def ev(title, end, **extra):
            return {'title': title, 'time_evidence': 'detail_popup', 'status': 'times_from_popup',
                    'end_utc': end.isoformat(), **extra}
        for gid in (111, 222):
            b = self.cog._read(gid)
            b['events'] = {'a': ev('Tundra Trading Station', reset), 'b': ev('Lucky Wheel', reset),
                           'c': ev('Mercenary Prestige', reset + timedelta(days=2)),
                           'd': ev('Foundry Battle', reset),  # battle cycle: not a deadline
                           'e': ev('Frostdragon Tyrant', reset),
                           'f': ev('Rule Guess', reset, duration_source='rule')}
            b['rules']['Frostdragon Tyrant'] = {'shop_window_hours': 55}
            b['alerts']['Lucky Wheel'] = False  # muted event entirely
            b['tyrant_likes'].update(start_date=fake_now.date().isoformat())
            self.cog._save(b, gid)
        run(self.cog._daily_reset_tick(fake_now))
        self.assertEqual(self.bot.channels[1110].sent, [
            '**Before reset**\n• Collect your Stamina and Intel rewards\n• Use your Arena attempts\n'
            '• Like the Frostdragon Tyrant for free gems (day 1 of 3)\n'
            '• Frostdragon Tyrant store closes at reset - spend what you have left\n'
            '• Tundra Trading Station closes at reset - spend what you have left'])
        texts = [j['text'] for j in self.jobs('chat_send')]
        self.assertEqual(texts, [
            '@all Before reset: collect your Stamina and Intel, and use your Arena attempts.',
            'Before reset: like the Frostdragon Tyrant for free gems.',
            'Also ending at reset: Frostdragon Tyrant, Tundra Trading Station. Spend or claim what you have left.'])
        self.assertTrue(all(ron.CHAT_TEXT.fullmatch(x) for x in texts))
        # the standalone likes reminder does not post a second time
        run(self.cog._tyrant_likes_tick(fake_now + timedelta(minutes=1)))
        self.assertEqual(len(self.bot.channels[1110].sent), 1)

    def test_pi_store_line_is_used_once_and_muted_arena_left_out(self):
        fake_now = datetime.now(timezone.utc).replace(hour=23, minute=43, second=0, microsecond=0)
        reset = fake_now.replace(hour=0, minute=0) + timedelta(days=1)
        for gid in (111, 222):
            b = self.cog._read(gid)
            b['alerts']['Arena'] = False
            b['events'] = {'a': {'title': 'Tundra Trading Station', 'time_evidence': 'detail_popup',
                                 'end_utc': reset.isoformat()}}
            self.cog._save(b, gid)
        self.pi_daily(fake_now, self.daily_item('stamina_000000002', 'Stamina', reset,
                      'x\nTundra Trading Station store closes soon - finalise purchases.'))
        run(self.cog._daily_reset_tick(fake_now + timedelta(minutes=3)))
        self.assertEqual(self.bot.channels[1110].sent, [
            '**Before reset**\n• Collect your Stamina and Intel rewards\n'
            '• Tundra Trading Station store closes soon - finalise purchases.'])

    def test_daily_settings_commands(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_daily_time.callback(self.cog, ctx, '23:30'))
        run(self.cog.ron_daily_chat.callback(self.cog, ctx, 'off'))
        cfg = ron.daily_reset_cfg(self.cog._read(222))
        self.assertEqual((cfg['hour'], cfg['minute'], cfg['chat']), (23, 30, False))
        run(self.cog.ron_daily_time.callback(self.cog, ctx, '25:00'))
        self.assertIn('HH:MM', ctx.sent[-1])
        run(self.cog.ron_prefix_daily.callback(self.cog, ctx, ''))
        self.assertIn('Today it would say:', ctx.sent[-1])
        denied = FakeCtx(222, manager=False)
        run(self.cog.ron_prefix_daily.callback(self.cog, denied, 'off'))
        self.assertTrue(ron.daily_reset_cfg(self.cog._read(222))['on'])
        run(self.cog.ron_prefix_daily.callback(self.cog, ctx, 'off'))
        self.assertFalse(ron.daily_reset_cfg(self.cog._read(222))['on'])
        run(self.cog._daily_reset_tick(datetime.now(timezone.utc).replace(hour=23, minute=59)))
        self.assertEqual(self.bot.channels[2220].sent, [])

    # ---- Help All control --------------------------------------------------------------
    def test_wos_chat_can_change_help_all_by_default(self):
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        self.sync(chat_item('chat_00000000004', '!ron helpall on'))
        self.assertEqual(len(self.jobs('help_control')), 1)

    def test_wos_chat_cannot_change_help_all_while_locked_and_unlock_reopens(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_helpall_lock.callback(self.cog, ctx))
        self.assertIn('locked', ctx.sent[0])
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        self.sync(chat_item('chat_00000000004', '!ron helpall on'))
        self.assertEqual(self.jobs('help_control'), [])
        self.assertIn('locked', self.jobs('chat_send')[0]['text'])
        run(self.cog.ron_helpall_unlock.callback(self.cog, ctx))
        self.assertTrue(ron.helpall_chat_allowed(self.cog._read(111)))

    def test_armed_wos_chat_command_queues_exactly_one_help_job(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_helpall_lock.callback(self.cog, ctx))
        run(self.cog.ron_helpall_arm.callback(self.cog, ctx, 10))
        self.assertIn('open for', ctx.sent[-1])
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        self.sync(chat_item('chat_00000000005', '!ron help all on'))
        self.sync(chat_item('chat_00000000006', '!ron helpall on'))
        jobs = self.jobs('help_control')
        self.assertEqual(len(jobs), 1)
        self.assertIs(jobs[0]['enabled'], True)
        offered = body(run(self.cog.control(FakeRequest(query={'revision': '0'}))))['jobs']
        self.assertIn({'id': jobs[0]['id'], 'kind': 'help_control', 'guild_id': offered[0]['guild_id'],
                       'enabled': True, 'expires_utc': jobs[0]['expires_utc']}, offered)

    def test_arming_expires_and_disarm_locks_again(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_helpall_lock.callback(self.cog, ctx))
        run(self.cog.ron_helpall_arm.callback(self.cog, ctx, 10))
        self.assertTrue(ron.helpall_armed(self.cog._read(222)))
        run(self.cog.ron_helpall_disarm.callback(self.cog, ctx))
        self.assertFalse(ron.helpall_armed(self.cog._read(222)))
        b = self.cog._read(222)
        b['helpall']['armed_until'] = stamp(1)
        self.assertFalse(ron.helpall_armed(b))

    def test_discord_command_toggles_help_all_and_pi_receipt_completes_it(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_helpall_on.callback(self.cog, ctx))
        job = self.jobs('help_control')[0]
        self.assertEqual(job['state'], 'queued')
        self.sync({'id': 'receipt_000000001', 'kind': 'status',
                   'data': {'job_id': job['id'], 'status': 'completed', 'detail': 'Help All ON'}})
        self.assertEqual([j['state'] for j in self.jobs('help_control')], ['completed'])
        run(self.cog.ron_helpall_on.callback(self.cog, ctx))
        self.assertEqual(len(self.jobs('help_control')), 2)

    def test_discord_monitor_commands_queue_offer_and_complete_jobs(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_monitor_off.callback(self.cog, ctx))
        job = self.jobs('monitor_control')[0]
        self.assertIs(job['enabled'], False)
        offered = body(run(self.cog.control(FakeRequest(query={'revision': '0'}))))['jobs']
        self.assertIn({'id': job['id'], 'kind': 'monitor_control', 'guild_id': offered[0]['guild_id'],
                       'enabled': False, 'expires_utc': job['expires_utc']}, offered)
        run(self.cog.ron_monitor_on.callback(self.cog, ctx))
        self.assertIn('already waiting', ctx.sent[-1])
        self.sync({'id': 'receipt_000000009', 'kind': 'status',
                   'data': {'job_id': job['id'], 'status': 'completed', 'detail': 'Monitor is OFF'}})
        self.assertEqual([j['state'] for j in self.jobs('monitor_control')], ['completed'])
        run(self.cog.ron_monitor_on.callback(self.cog, ctx))
        self.assertEqual(len(self.jobs('monitor_control')), 2)
        self.sync({'id': 'caps_0000000002', 'kind': 'capabilities', 'data': {'monitor_enabled': True}})
        run(self.cog.ron_monitor_status.callback(self.cog, ctx))
        self.assertIn('ON', ctx.sent[-1])

    def test_wos_helpall_status_is_read_only_and_public(self):
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': True, 'healer_enabled': True}})
        self.sync(chat_item('chat_00000000007', '!ron helpall status'))
        self.assertEqual(self.jobs('help_control'), [])
        self.assertIn('Help All is ON', self.jobs('chat_send')[0]['text'])

    def test_helpall_switch_is_announced_once_in_alliance_chat(self):
        # First report is only the baseline: nothing typed.
        self.sync({'id': 'caps_0000000010', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': True, 'healer_enabled': False}})
        self.assertEqual(self.jobs('chat_send'), [])
        # Same state again: nothing typed.
        self.sync({'id': 'caps_0000000011', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': True, 'healer_enabled': False}})
        self.assertEqual(self.jobs('chat_send'), [])
        # Real switch to ON: exactly one line, across every guild.
        on = {'id': 'caps_0000000012', 'kind': 'capabilities',
              'data': {'chat_send_calibrated': True, 'healer_enabled': True}}
        self.sync(on)
        self.assertEqual([j['text'] for j in self.jobs('chat_send')], ['Ron: Help All is now ON.'])
        # The Pi resending the same report (retry/restart) must not type it twice.
        self.sync(on)
        self.assertEqual(len(self.jobs('chat_send')), 1)
        # Switch to OFF is announced too.
        self.sync({'id': 'caps_0000000013', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': True, 'healer_enabled': False}})
        self.assertEqual([j['text'] for j in self.jobs('chat_send')][-1], 'Ron: Help All is now OFF.')

    def test_helpall_switch_not_queued_when_send_uncalibrated(self):
        self.sync({'id': 'caps_0000000020', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': False, 'healer_enabled': False}})
        self.sync({'id': 'caps_0000000021', 'kind': 'capabilities',
                   'data': {'chat_send_calibrated': False, 'healer_enabled': True}})
        self.assertEqual(self.jobs('chat_send'), [])

    def rescue_mode(self, on):
        states = {}
        changed = self.cog._set_rescue(on, 'test', states, self.cog._guild_ids())
        for gid in changed:
            self.cog._save(states[gid], gid)

    def test_rescue_report_posts_to_ron_channels(self):
        self.rescue_mode(True)
        resp = run(self.cog.rescue(FakeRequest({'stage': 'restarted', 'detail': 'Reopened the game @everyone'})))
        self.assertEqual(body(resp), {'ok': True})
        for gid in (111, 222):
            sent = [d for d in self.cog._read(gid)['deliveries'].values() if d['data'].get('notice_type') == 'rescue']
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]['channel_id'], gid * 10)
        text = ron.alert_text('Ron rescue', {'notice_type': 'rescue', 'text': 'Reopened the game @everyone'})
        self.assertIn('Ron rescue', text)
        self.assertNotIn('@everyone', text)

    def test_rescue_rejects_bad_stage_and_bad_key(self):
        with self.assertRaises(ron.web.HTTPBadRequest):
            run(self.cog.rescue(FakeRequest({'stage': 'nonsense'})))
        bad = FakeRequest({'stage': 'back'})
        bad.headers = {'Authorization': 'Bearer wrong'}
        with self.assertRaises(ron.web.HTTPUnauthorized):
            run(self.cog.rescue(bad))

    def test_rescue_look_is_logged_not_posted(self):
        run(self.cog.rescue(FakeRequest({'stage': 'look', 'detail': 'waiting; away 1'})))
        for gid in (111, 222):
            self.assertEqual([d for d in self.cog._read(gid)['deliveries'].values()
                              if d['data'].get('notice_type') == 'rescue'], [])

    def test_rescue_is_silent_while_rescue_mode_is_off(self):
        self.assertFalse(self.cog._rescue_on())                  # OFF by default
        self.assertTrue(body(run(self.cog.rescue(FakeRequest({'stage': 'back'}))))['skipped'])
        for gid in (111, 222):
            self.assertEqual([d for d in self.cog._read(gid)['deliveries'].values()
                              if d['data'].get('notice_type') == 'rescue'], [])

    def test_rescue_mode_from_discord_and_from_the_pi_dashboard(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_prefix_rescue.callback(self.cog, ctx, 'on'))
        self.assertTrue(self.cog._rescue_on())
        notes = [d for d in self.cog._read(111)['deliveries'].values() if d['data'].get('notice_type') == 'ron_note']
        self.assertTrue(any('rescue mode ON' in d['data']['text'] for d in notes))
        run(self.cog.ron_prefix_rescue.callback(self.cog, ctx, 'on'))
        self.assertIn('already', ctx.sent[-1])
        run(self.cog.ron_prefix_rescue.callback(self.cog, ctx, 'status'))
        self.assertIn('**ON**', ctx.sent[-1])
        self.assertTrue(body(run(self.cog.control(FakeRequest(query={'revision': '0', 'wait': '0'}))))['rescue'])
        # The dashboard switch arrives through the normal sync and is applied once.
        item = {'id': 'rescue_0000000001', 'kind': 'rescue', 'data': {'enabled': False, 'source': 'dashboard'}}
        self.assertEqual(body(run(self.cog.sync(FakeRequest({'updates': [item]}))))['ack'], ['rescue_0000000001'])
        self.assertFalse(self.cog._rescue_on())
        run(self.cog.sync(FakeRequest({'updates': [item]})))
        offs = [d for d in self.cog._read(111)['deliveries'].values()
                if d['data'].get('notice_type') == 'ron_note' and 'rescue mode OFF' in d['data']['text']]
        self.assertEqual(len(offs), 1)                         # a repeated report posts nothing more
        denied = FakeCtx(222, manager=False)
        run(self.cog.ron_prefix_rescue.callback(self.cog, denied, 'on'))
        self.assertFalse(self.cog._rescue_on())

    def test_versions_are_announced_once_each(self):
        caps = {'id': 'caps_0000000090', 'kind': 'capabilities',
                'data': {'monitor_enabled': True, 'pi_release': 'ron-pi-v2.14.0'}}
        run(self.cog.sync(FakeRequest({'updates': [caps]})))
        run(self.cog.sync(FakeRequest({'updates': [{**caps, 'id': 'caps_0000000091'}]})))
        notes = [d['data']['text'] for d in self.cog._read(111)['deliveries'].values()
                 if d['data'].get('notice_type') == 'ron_note']
        self.assertEqual(sum('ron-pi-v2.14.0' in n for n in notes), 1)
        self.assertEqual(self.cog._read(111)['bridge_capabilities']['pi_release'], 'ron-pi-v2.14.0')
        run(self.cog.announce_release())
        run(self.cog.announce_release())
        notes = [d['data']['text'] for d in self.cog._read(222)['deliveries'].values()
                 if d['data'].get('notice_type') == 'ron_note']
        self.assertEqual(sum(ron.__version__ in n and 'HotBot' in n for n in notes), 1)
        r = FakeRequest(); r.headers['User-Agent'] = 'ron-map-scan/1.23.0'
        reply = body(run(self.cog.map_next(r)))
        self.assertIn('rescue', reply)
        run(self.cog.map_next(r))
        notes = [d['data']['text'] for d in self.cog._read(111)['deliveries'].values()
                 if d['data'].get('notice_type') == 'ron_note']
        self.assertEqual(sum('scanner updated to 1.23.0' in n for n in notes), 1)

    def test_saved_two_minute_chat_check_moves_to_five(self):
        self.assertEqual(ron.normalize({'schedules': {'chat': {'enabled': True, 'cadence': 'periodic',
                                                               'interval_seconds': 120}}})['schedules']['chat']['interval_seconds'], 300)
        self.assertEqual(ron.normalize({'schedules': {'chat': {'enabled': True, 'cadence': 'periodic',
                                                               'interval_seconds': 90}}})['schedules']['chat']['interval_seconds'], 90)
        self.assertEqual(ron.baseline()['schedules']['chat']['interval_seconds'], 300)

    def test_rescue_picture_is_posted_and_rate_limited(self):
        self.rescue_mode(True)
        class Pic(FakeRequest):
            def __init__(self, data):
                super().__init__()
                self.data = data

                self.content = self

            async def iter_chunked(self, n):
                for i in range(0, len(self.data), n):
                    yield self.data[i:i + n]
        sent = []

        async def fake_send(gid, cid, text, data=None, name=None):
            sent.append((gid, cid, name))
            return True
        self.cog._map_send = fake_send
        self.assertEqual(body(run(self.cog.rescue_image(Pic(b'\xff\xd8' + b'x' * 300_000)))), {'ok': True})
        self.assertEqual(sorted(sent), [(111, 1110, 'ron-tablet.jpg'), (222, 2220, 'ron-tablet.jpg')])
        self.assertTrue(body(run(self.cog.rescue_image(Pic(b'\xff\xd8again'))))['skipped'])
        self.assertEqual(len(sent), 2)
        with self.assertRaises(ron.web.HTTPBadRequest):
            run(self.cog.rescue_image(Pic(b'not a jpeg')))

    # ---- prefix commands ---------------------------------------------------------------
    def test_prefix_commands_require_manage_server(self):
        ctx = FakeCtx(111, manager=False)
        run(self.cog.ron_prefix_say.callback(self.cog, ctx, message='hello'))
        self.assertIn('Manage Server', ctx.sent[0])
        self.assertEqual(self.jobs('chat_send'), [])
        outsider = FakeCtx(999)
        run(self.cog.ron_prefix_status.callback(self.cog, outsider))
        self.assertIn('configured HotBot server', outsider.sent[0])

    def test_prefix_say_check_status_and_chat(self):
        ctx = FakeCtx(222)
        run(self.cog.ron_prefix_say.callback(self.cog, ctx, message='Good luck everyone'))
        self.assertIn('Queued for WoS Alliance Chat', ctx.sent[-1])
        run(self.cog.ron_prefix_check.callback(self.cog, ctx, 'task'))
        self.assertTrue(ctx.sent[-1].startswith('Queued: task_list'))
        run(self.cog.ron_prefix_check.callback(self.cog, ctx, 'task'))
        self.assertTrue(ctx.sent[-1].startswith('Already queued'))
        run(self.cog.ron_prefix_check.callback(self.cog, ctx, 'nonsense'))
        self.assertIn('Usage', ctx.sent[-1])
        run(self.cog.ron_prefix_status.callback(self.cog, ctx))
        self.assertIn('Alliance Help All', ctx.sent[-1])
        run(self.cog.ron_prefix_chat.callback(self.cog, ctx))
        self.assertEqual(len(ctx.dms), 1)

    # ---- dashboard link ----------------------------------------------------------------
    def test_dashboard_link_is_private_validated_and_never_saved(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_prefix_dashboard.callback(self.cog, ctx))
        self.assertIn('not reported', ctx.dms[0])
        good = 'http://192.168.1.100:8765/?token=abcDEF1234567890_-xyz'
        self.sync({'id': 'caps_0000000011', 'kind': 'capabilities', 'data': {'dashboard_url': good}})
        self.sync({'id': 'caps_0000000012', 'kind': 'capabilities',
                   'data': {'dashboard_url': 'http://evil.example/?token=abcDEF1234567890'}})
        ctx2 = FakeCtx(222)
        run(self.cog.ron_prefix_dashboard.callback(self.cog, ctx2))
        self.assertIn(good, ctx2.dms[0])
        self.assertNotIn(good, ctx2.sent[0])  # the channel only gets a notice, the link goes by DM
        for gid in (111, 222):
            self.assertNotIn('abcDEF1234567890', json.dumps(self.cog._read(gid)))
        run(self.cog.ron_prefix_dashboard.callback(self.cog, FakeCtx(111, manager=False)))
        restarted = ron.RonBurgundyCog(self.bot)
        self.assertIsNone(restarted._dashboard_link)

    # ---- restart persistence -----------------------------------------------------------
    def test_arming_and_queued_jobs_survive_a_restart(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_helpall_arm.callback(self.cog, ctx, 30))
        run(self.cog.ron_prefix_say.callback(self.cog, ctx, message='Persist me'))
        restarted = ron.RonBurgundyCog(self.bot)
        self.assertTrue(ron.helpall_armed(restarted._read(111)))
        self.assertEqual([j['text'] for j in restarted._read(111)['jobs'] if j['kind'] == 'chat_send'], ['Persist me'])

    def test_old_saved_files_without_new_keys_still_load(self):
        old = ron.baseline()
        old.pop('helpall')
        ron.save_guild_json(111, ron.DATA, old)
        self.assertIn('helpall', self.cog._read(111))

    def test_existing_slash_and_job_names_are_preserved(self):
        for name in ('calendar', 'mail', 'task_list', 'chat', 'help', 'notice', 'personal', 'chat_send'):
            self.assertIn(name, ron.JOBS)
        for command in ('status_cmd', 'events_cmd', 'alerts_cmd', 'alert_cmd', 'rule_cmd', 'info_cmd',
                        'interval_cmd', 'channel_cmd', 'retry_failed_cmd', 'chat_send_cmd', 'diagnose_cmd',
                        'chat_recent_cmd', 'check_cmd', 'schedule_cmd', 'plan_set_cmd', 'plan_cmd',
                        'plan_editor_cmd', 'plan_pending_cmd', 'plan_approve_cmd'):
            self.assertTrue(hasattr(ron.RonBurgundyCog, command), command)

class RemindCommandTests(RonCogTests):
    """!ron remind ...: adjustable event reminders travel to the Pi inside `rules`."""

    def rules(self, gid=111):
        return self.cog._read(gid)['rules']

    def test_default_summary_and_help(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_prefix_remind.callback(self.cog, ctx))
        self.assertIn('Daily briefing: **ON**', ctx.sent[-1])
        self.assertIn('All-events mode: **OFF**', ctx.sent[-1])
        run(self.cog.ron_remind_help.callback(self.cog, ctx))
        self.assertIn('remind hours', ctx.sent[-1])

    def test_hours_event_hours_add_remove_reset(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_remind_hours.callback(self.cog, ctx, '1', '24', '12'))
        self.assertEqual(self.rules()['__reminders__']['end_hours'], [24, 12, 1])
        run(self.cog.ron_remind_hours.callback(self.cog, ctx, 'banana'))
        self.assertIn('numbers of hours', ctx.sent[-1])
        self.assertEqual(self.rules()['__reminders__']['end_hours'], [24, 12, 1])
        run(self.cog.ron_remind_eventhours.callback(self.cog, ctx, 'Mercenary Prestige', '48', '0.5'))
        self.assertEqual(self.rules()['Mercenary Prestige']['end_hours'], [48, 0.5])
        run(self.cog.ron_remind_eventhours.callback(self.cog, ctx, 'Mercenary Prestige', 'default'))
        self.assertNotIn('end_hours', self.rules()['Mercenary Prestige'])
        run(self.cog.ron_remind_add.callback(self.cog, ctx, event='"Lucky Wheel"'))
        self.assertIs(self.rules()['Lucky Wheel']['end_on'], True)
        run(self.cog.ron_remind_remove.callback(self.cog, ctx, event="Mercenary Prestige"))
        self.assertIs(self.rules()['Mercenary Prestige']['end_on'], False)
        run(self.cog.ron_remind_default.callback(self.cog, ctx, event="Lucky Wheel"))
        self.assertNotIn('Lucky Wheel', self.rules())
        run(self.cog.ron_remind_all.callback(self.cog, ctx, 'on'))
        self.assertIs(self.rules()['__reminders__']['all']['on'], True)
        run(self.cog.ron_remind_all_hours.callback(self.cog, ctx, '3', '1'))
        self.assertEqual(self.rules()['__reminders__']['all']['hours'], [3, 1])
        run(self.cog.ron_remind_reset.callback(self.cog, ctx))
        self.assertEqual(self.rules()['__reminders__'], {})

    def test_briefing_and_store_settings_validate(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_remind_briefing_time.callback(self.cog, ctx, '06:15'))
        d = self.rules()['__reminders__']['digest']
        self.assertEqual((d['hour'], d['minute']), (6, 15))
        run(self.cog.ron_remind_briefing_time.callback(self.cog, ctx, '25:99'))
        self.assertIn('HH:MM', ctx.sent[-1])
        run(self.cog.ron_remind_briefing_days.callback(self.cog, ctx, 20))
        self.assertIn('0-14', ctx.sent[-1])
        run(self.cog.ron_remind_briefing.callback(self.cog, ctx, 'off'))
        self.assertIs(self.rules()['__reminders__']['digest']['on'], False)
        run(self.cog.ron_remind_store_hours.callback(self.cog, ctx, '2', '1'))
        self.assertEqual(self.rules()['__reminders__']['store']['hours'], [2, 1])
        run(self.cog.ron_remind_store_daily.callback(self.cog, ctx, 'off'))
        self.assertIs(self.rules()['__reminders__']['store']['with_daily'], False)
        run(self.cog.ron_remind_storewindow.callback(self.cog, ctx, 'Frostdragon Tyrant', 40))
        self.assertEqual(self.rules()['Frostdragon Tyrant']['shop_window_hours'], 40)

    def test_settings_reach_the_pi_and_need_manager(self):
        ctx = FakeCtx(111)
        run(self.cog.ron_remind_hours.callback(self.cog, ctx, '6'))
        sent = body(run(self.cog.control(FakeRequest(query={'revision': '0'}))))
        self.assertEqual(sent['rules']['__reminders__']['end_hours'], [6])
        denied = FakeCtx(111, manager=False)
        run(self.cog.ron_remind_hours.callback(self.cog, denied, '3'))
        self.assertEqual(self.rules()['__reminders__']['end_hours'], [6])

    def test_briefing_and_end_reminder_notices_are_delivered(self):
        briefing = {'id': 'eventplan_brief', 'kind': 'notification', 'data': {
            'title': 'Event briefing', 'summary': '**Ending soon**\n• **Mercenary Prestige** ends in 23 h',
            'action_required': True, 'notice_type': 'urgent_text', 'briefing': True, 'event_rule': True}}
        end = {'id': 'eventplan_end', 'kind': 'notification', 'data': {
            'title': 'Mercenary Prestige — ending reminder', 'summary': '**Mercenary Prestige** ends in about 1 h.',
            'action_required': True, 'notice_type': 'urgent_text', 'event_rule': True}}
        self.sync(briefing, end)
        queued = [d for gid in (111, 222) for d in self.cog._read(gid)['deliveries'].values()]
        titles = sorted({d['title'] for d in queued})
        self.assertEqual(titles, ['Event briefing', 'Mercenary Prestige — ending reminder'])
        text = ron.alert_text('Event briefing', next(d for d in queued if d['title'] == 'Event briefing')['data'])
        self.assertIn('\n• **Mercenary Prestige**', text)
        self.assertNotIn('action required', text)
        text2 = ron.alert_text('Mercenary Prestige — ending reminder',
                               next(d for d in queued if d['title'].endswith('ending reminder'))['data'])
        self.assertIn('action required', text2)


    # ---- post-Tyrant "like for gems" reminder ------------------------------------------
    def likes(self, gid=111):
        return ron.tyrant_likes_cfg(self.cog._read(gid))

    def tyrant_item(self, ident, battle, **extra):
        data = {'title': 'Frostdragon Tyrant', 'summary': 'Frostdragon Tyrant battle starts soon.',
                'action_required': True, 'deadline_utc': battle.isoformat(), **extra}
        return {'id': ident, 'kind': 'notification', 'data': data}

    def test_tyrant_battle_notice_opens_the_like_window_on_its_utc_day(self):
        battle = datetime.now(timezone.utc).replace(hour=18, minute=0, second=0, microsecond=0)
        self.sync(self.tyrant_item('tyrant_battle_01', battle))
        for gid in (111, 222):
            self.assertEqual(self.likes(gid)['start_date'], battle.date().isoformat())
        # 23:30 UTC battle finishes after reset, so its first like day is the next UTC day
        late = battle.replace(hour=23, minute=30) + timedelta(days=1)
        self.sync(self.tyrant_item('tyrant_battle_02', late))
        self.assertEqual(self.likes()['start_date'], (late.date() + timedelta(days=1)).isoformat())

    def test_store_end_and_signup_notices_do_not_open_the_window(self):
        soon = datetime.now(timezone.utc) + timedelta(hours=2)
        self.sync(self.tyrant_item('tyrant_store_001', soon, summary='Frostdragon Tyrant store closes in 1 h'),
                  {'id': 'tyrant_end_00001', 'kind': 'notification', 'data': {
                      'title': 'Frostdragon Tyrant — ending reminder', 'summary': 'ends in about 1 h.',
                      'action_required': True, 'deadline_utc': soon.isoformat()}},
                  self.tyrant_item('tyrant_sign_0001', soon, summary='Sign up for Frostdragon Tyrant'),
                  self.tyrant_item('tyrant_old_00001', soon - timedelta(days=5)))
        self.assertIsNone(self.likes()['start_date'])

    def test_like_reminder_posts_once_per_day_at_the_set_time_in_every_guild(self):
        for gid in (111, 222):  # standalone mode: daily "Before reset" message off
            b = self.cog._read(gid)
            b['daily_reset_cfg']['on'] = False
            self.cog._save(b, gid)
        day = datetime(2026, 10, 25, tzinfo=timezone.utc)
        for gid in (111, 222):
            b = self.cog._read(gid)
            b['tyrant_likes'].update(start_date='2026-10-25')
            self.cog._save(b, gid)
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': True}})
        run(self.cog._tyrant_likes_tick(day.replace(hour=23, minute=44)))
        self.assertEqual(self.bot.channels[1110].sent, [])  # not yet 23:45
        run(self.cog._tyrant_likes_tick(day.replace(hour=23, minute=45, second=10)))
        for cid in (1110, 2220):
            self.assertEqual(len(self.bot.channels[cid].sent), 1)
            self.assertEqual(self.bot.channels[cid].sent[0],
                             '**Before reset**\n• Like the Frostdragon Tyrant for free gems (day 1 of 3)')
        chat = [j for j in self.jobs('chat_send') if j['id'].startswith('chat_tyrantlike_')]
        self.assertEqual(len(chat), 1)  # one tablet, typed once
        self.assertTrue(ron.CHAT_TEXT.fullmatch(chat[0]['text']))
        self.assertEqual(chat[0]['expires_utc'], '2026-10-26T00:00:00+00:00')
        # restart: a fresh cog reading the same files does not post the day again
        self.cog = ron.RonBurgundyCog(self.bot)
        self._pin_ticks()
        run(self.cog._tyrant_likes_tick(day.replace(hour=23, minute=50)))
        self.assertEqual(len(self.bot.channels[1110].sent), 1)
        self.assertEqual(len([j for j in self.jobs('chat_send') if j['id'].startswith('chat_tyrantlike_')]), 1)
        # day 3 posts; day 4 is outside the window
        run(self.cog._tyrant_likes_tick(day.replace(day=27, hour=23, minute=46)))
        self.assertIn('(day 3 of 3)', self.bot.channels[1110].sent[-1])
        run(self.cog._tyrant_likes_tick(day.replace(day=28, hour=23, minute=46)))
        self.assertEqual(len(self.bot.channels[1110].sent), 2)

    def test_no_chat_line_when_send_is_not_calibrated_or_chat_is_off(self):
        for gid in (111, 222):  # standalone mode: daily "Before reset" message off
            b = self.cog._read(gid)
            b['daily_reset_cfg']['on'] = False
            self.cog._save(b, gid)
        self.sync({'id': 'caps_0000000001', 'kind': 'capabilities', 'data': {'chat_send_calibrated': False}})
        b = self.cog._read(111)
        b['tyrant_likes'].update(start_date='2026-10-25')
        self.cog._save(b, 111)
        run(self.cog._tyrant_likes_tick(datetime(2026, 10, 25, 23, 46, tzinfo=timezone.utc)))
        self.assertEqual(len(self.bot.channels[1110].sent), 1)
        self.assertEqual(self.bot.channels[2220].sent, [])  # no window in that guild
        self.assertEqual(self.jobs('chat_send'), [])

    def test_likes_commands_need_manager_and_persist(self):
        ctx = FakeCtx(222)
        today = datetime.now(timezone.utc).date()
        run(self.cog.ron_likes_days.callback(self.cog, ctx, '4'))
        run(self.cog.ron_likes_time.callback(self.cog, ctx, '23:30'))
        run(self.cog.ron_likes_start.callback(self.cog, ctx, ''))
        cfg = self.likes(222)
        self.assertEqual((cfg['days'], cfg['hour'], cfg['minute'], cfg['start_date']),
                         (4, 23, 30, today.isoformat()))
        self.assertIsNone(self.likes(111)['start_date'])  # per guild
        run(self.cog.ron_likes_start.callback(self.cog, ctx, 'not-a-date'))
        self.assertIn('YYYY-MM-DD', ctx.sent[-1])
        run(self.cog.ron_likes_days.callback(self.cog, ctx, '40'))
        self.assertEqual(self.likes(222)['days'], 4)
        run(self.cog.ron_likes_stop.callback(self.cog, ctx))
        self.assertIsNone(self.likes(222)['start_date'])
        # a stopped window is not reopened by a later notice for the same battle
        battle = datetime.combine(today, datetime.min.time(), timezone.utc) + timedelta(hours=12)
        self.sync(self.tyrant_item('tyrant_battle_09', battle))
        self.assertIsNone(self.likes(222)['start_date'])
        denied = FakeCtx(222, manager=False)
        run(self.cog.ron_prefix_likes.callback(self.cog, denied, 'off'))
        self.assertTrue(self.likes(222)['on'])
        run(self.cog.ron_prefix_likes.callback(self.cog, ctx, 'off'))
        self.assertFalse(self.likes(222)['on'])
        run(self.cog.ron_prefix_likes.callback(self.cog, ctx, ''))
        self.assertIn('Frostdragon Tyrant likes reminder', ctx.sent[-1])

    def test_old_saved_state_without_likes_loads_with_defaults(self):
        b = self.cog._read(111)
        b.pop('tyrant_likes')
        ron.save_guild_json(111, ron.DATA, b)
        cfg = self.likes(111)
        self.assertEqual((cfg['on'], cfg['days'], cfg['hour'], cfg['minute']), (True, 3, 23, 45))


class MapScanTests(RonCogTests):
    """`!ron map`: pausing, recovery, posting once, restarts and leaving the monitor as it was."""

    def caps(self, on):
        self.n = getattr(self, 'n', 0) + 1
        self.sync({'id': f'caps_map_{self.n:07d}', 'kind': 'capabilities', 'data': {'monitor_enabled': on}})

    def pi_applies(self):
        """The Pi collects the waiting monitor switch, applies it and reports back."""
        job = next(j for j in self.jobs('monitor_control') if j['state'] == 'queued')
        self.n = getattr(self, 'n', 0) + 1
        self.sync({'id': f'done_map_{self.n:07d}', 'kind': 'status', 'data': {'job_id': job['id'], 'status': 'completed'}})
        self.caps(job['enabled'])
        return job['enabled']

    def next(self):
        return body(run(self.cog.map_next(FakeRequest())))['job']

    def tell(self, ident, state, detail=''):
        return body(run(self.cog.map_status(FakeRequest({'id': ident, 'state': state, 'detail': detail}))))

    def tick(self, minutes=0):
        run(self.cog._map_tick(datetime.now(timezone.utc) + timedelta(minutes=minutes)))

    def sent(self):
        return self.bot.channels[2220].sent

    def start(self, monitor=True):
        self.caps(monitor)
        self.next()
        return run(self.cog._map_start(222, 2220))

    def test_refuses_when_scanner_is_not_running(self):
        self.assertIn('not running', run(self.cog._map_start(222, 2220)))
        self.assertEqual(self.jobs('monitor_control'), [])

    def test_waits_for_monitor_then_puts_it_back_on(self):
        self.assertIn('queued', self.start())
        self.assertIsNone(self.next())          # Ron still has the tablet
        self.assertFalse(self.pi_applies())
        ident = self.next()['id']
        self.assertEqual(self.tell(ident, 'running', '5 screenshots taken'), {'stop': False})
        self.assertIsNone(self.next())          # never offered twice
        self.tell(ident, 'completed', '40 screenshots, 1 picture.')
        self.assertEqual(self.sent(), ['**Map scan finished.** 40 screenshots, 1 picture.'])
        self.assertTrue(self.pi_applies())
        self.tick(); self.tick(60)
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(len(self.jobs('monitor_control')), 2)

    def test_monitor_that_was_off_stays_off(self):
        self.start(monitor=False)
        self.tell(self.next()['id'], 'completed', 'x')
        self.tick()
        self.assertEqual(self.jobs('monitor_control'), [])

    def test_lost_tablet_is_recovered_by_ron_then_scanned_again(self):
        self.start(monitor=False)
        ident = self.next()['id']
        for _ in range(3):
            self.tell(ident, 'lost', 'not on the map')
            self.assertIsNone(self.next())
            self.assertTrue(self.pi_applies())      # Ron's monitor brings the map back
            self.tick(1); self.assertIsNone(self.next())
            self.tick(5); self.assertFalse(self.pi_applies())
            self.assertEqual(self.next()['id'], ident)
        self.tell(ident, 'lost', 'still not on the map')
        self.assertIn('failed', self.sent()[-1])
        if any(j['state'] == 'queued' for j in self.jobs('monitor_control')):
            self.assertFalse(self.pi_applies())
        self.assertFalse(self.cog._map_monitor_on())

    def test_timeouts_never_leave_the_monitor_off(self):
        self.start(); self.pi_applies()
        self.tell(self.next()['id'], 'running')
        self.tick(13)
        self.assertIn('stopped answering', self.sent()[-1])
        self.assertTrue(self.pi_applies())

    def test_updated_scanner_never_retries_a_failed_scan_by_itself(self):
        def poll(version):
            r = FakeRequest()
            r.headers['User-Agent'] = 'ron-map-scan/' + version
            return body(run(self.cog.map_next(r)))['job']
        self.start(); self.pi_applies()
        ident = poll('1.0.0')['id']
        self.tell(ident, 'failed', 'adb: no')
        self.assertTrue(self.pi_applies()); self.tick()
        self.assertIsNone(poll('1.0.0'))
        self.assertIsNone(poll('1.1.0'))             # a new scanner does not start anything
        self.assertIsNone(poll('1.1.0'))
        self.assertEqual(self.cog._map_read()['state'], 'failed')

    def test_outdated_scanner_is_stopped_and_nothing_restarts_by_itself(self):
        def req(version, payload=None):
            r = FakeRequest(payload)
            r.headers['User-Agent'] = 'ron-map-scan/' + version
            return r
        self.start(monitor=False)
        ident = body(run(self.cog.map_next(req('1.8.0'))))['job']['id']
        msg = {'id': ident, 'state': 'running', 'detail': 'x'}
        self.assertEqual(body(run(self.cog.map_status(req('1.8.0', msg)))), {'stop': True})
        run(self.cog.map_status(req('1.8.0', {**msg, 'state': 'failed'})))
        self.assertIsNone(body(run(self.cog.map_next(req('1.8.0'))))['job'])
        self.assertIsNone(body(run(self.cog.map_next(req(ron.MAP_SCANNER_MIN))))['job'])
        self.assertEqual(self.cog._map_read()['state'], 'failed')

    def test_finished_scan_is_never_redone_by_a_newer_scanner(self):
        def poll(version):
            r = FakeRequest(); r.headers['User-Agent'] = 'ron-map-scan/' + version
            return body(run(self.cog.map_next(r)))['job']
        self.start(monitor=False)
        poll('1.12.0')
        m = self.cog._map_read(); m['state'] = 'completed'; self.cog._map_save(m)
        self.assertIsNone(poll('1.12.0'))
        self.assertIsNone(poll(ron.MAP_SCANNER_MIN))
        self.assertIsNone(poll('99.0.0'))
        self.assertEqual(self.cog._map_read()['state'], 'completed')

    def test_planner_link_serves_the_page_and_the_latest_banners(self):
        if not hasattr(ron.web, 'Response'):
            self.skipTest('real aiohttp is needed')
        with self.assertRaises(ron.web.HTTPNotFound):            # no scan yet
            run(self.cog.planner_banners(FakeRequest()))
        ron.save_global_json(ron.MAP_BANNER_DATA, {'scan': 'm1', 'complete': True,
                             'items': [['APX', 'Banner', 494.2, 507.0, 1, 1], ['nom', 'Farm', 300, 500, 1, 1]]})
        got = json.loads(run(self.cog.planner_banners(FakeRequest())).body)
        self.assertEqual(got['banners'], [['APX', 494, 507]])
        self.assertEqual(got['other'], [['nom', 'Farm', 300, 500]])
        again = json.loads(run(self.cog.planner_banners(FakeRequest())).body)
        self.assertEqual(again['made'], got['made'])               # the same scan keeps its time
        page = run(self.cog.planner_page(FakeRequest()))
        self.assertTrue(str(page._path).endswith('territory_planner.html'))
        self.assertIn('/map/banners.json', page._path.read_text('utf-8'))

    def test_shared_alliance_plans_save_list_and_go_back(self):
        if not hasattr(ron.web, 'Response'):
            self.skipTest('real aiohttp is needed')

        def req(tag, body=None, query=None):
            r = FakeRequest(query=query or {})
            r.match_info = {'tag': tag}
            if body is not None:
                data = json.dumps(body).encode()

                async def chunks(n):
                    yield data
                r.content = types.SimpleNamespace(iter_chunked=chunks)
            return r
        plan = lambda n: {'v': 3, 'cur': 'APX', 'al': {'APX': {'b': [[n, n]], 'hq': []}}, 'scan': {'big': 1}}
        self.assertEqual(body(run(self.cog.planner_plans(FakeRequest()))), {})
        with self.assertRaises(ron.web.HTTPNotFound):
            run(self.cog.planner_plan_get(req('APX')))
        got = body(run(self.cog.planner_plan_save(req('APX', {'by': 'Dex', 'state': plan(1)}))))
        self.assertEqual(got['v'], 0)
        with self.assertRaises(ron.web.HTTPTooManyRequests):    # one save every few seconds per alliance
            run(self.cog.planner_plan_save(req('APX', {'by': 'Dex', 'state': plan(2)})))
        self.cog._plan_last['APX'] -= 10
        run(self.cog.planner_plan_save(req('APX', {'by': 'Sam', 'state': plan(2)})))
        run(self.cog.planner_plan_save(req('BOS', {'state': plan(9)})))
        listed = body(run(self.cog.planner_plans(FakeRequest())))
        self.assertEqual(sorted(listed), ['APX', 'BOS'])
        self.assertEqual((listed['APX']['by'], listed['APX']['n']), ('Sam', 2))
        latest = body(run(self.cog.planner_plan_get(req('APX'))))
        self.assertEqual(latest['state']['al']['APX']['b'], [[2, 2]])
        self.assertNotIn('scan', latest['state'])                  # the scan is HotBot's, not saved twice
        self.assertEqual([h['by'] for h in latest['history']], ['Sam', 'Dex'])
        older = body(run(self.cog.planner_plan_get(req('APX', query={'v': '0'}))))
        self.assertEqual(older['state']['al']['APX']['b'], [[1, 1]])  # go back to an earlier save
        for bad in ({'state': {'v': 2}}, {'nope': 1}):
            self.cog._plan_last['APX'] -= 10
            with self.assertRaises(ron.web.HTTPBadRequest):
                run(self.cog.planner_plan_save(req('APX', bad)))
        with self.assertRaises(ron.web.HTTPNotFound):
            run(self.cog.planner_plan_get(req('../x')))
        for k in range(32):                                          # only the last 30 are kept
            self.cog._plan_last['BOS'] = -99
            run(self.cog.planner_plan_save(req('BOS', {'state': plan(k)})))
        self.assertEqual(body(run(self.cog.planner_plans(FakeRequest())))['BOS']['n'], 30)

    def test_banner_sweep_only_when_asked_and_posts_banners_json(self):
        from unittest import mock
        def poll(version):
            r = FakeRequest(); r.headers['User-Agent'] = 'ron-map-scan/' + version
            return body(run(self.cog.map_next(r)))['job']
        self.start(monitor=False)
        poll('1.17.5')
        m = self.cog._map_read(); m['state'] = 'completed'; self.cog._map_save(m)
        self.assertIsNone(poll('1.17.5'))
        self.assertIsNone(poll('1.18.0'))            # never starts by itself
        self.assertEqual(self.cog._map_read()['state'], 'completed')
        self.assertIn('queued', run(self.cog._map_start(222, 2220, kind='banners')))
        job = poll('1.18.0') or poll('1.18.0')
        self.assertEqual(self.cog._map_read()['kind'], 'banners')
        self.assertTrue(job['cells'])
        found = [('APX', 'Banner', 600, 960), ('nom', 'Farm', 300, 500)]
        with mock.patch.object(ron, 'read_view', return_value=(found, (1200, 1920))):
            r = FakeRequest(query={'id': job['id'], 'x': '500', 'y': '400', 'off': '[[0.02,0.01],[-0.01,0.02]]'})
            async def chunks(n):
                yield b'jpeg'
            r.content = types.SimpleNamespace(iter_chunked=chunks)
            got = body(run(self.cog.map_read(r)))
        self.assertEqual(got['labels'], 2)
        self.assertEqual(got['total'], 1)
        # scanner 1.30.0 reads the names on the Pi and sends just them: no picture, no reading here
        names = json.dumps({'found': [['APX', 'Banner', 300, 960]], 'size': [1200, 1920],
                            'seen': ['[APX]Alliance', 'Banner'], 'spot': [505, 402]}).encode()
        with mock.patch.object(ron, 'read_view', side_effect=AssertionError('read on HotBot')):
            r = FakeRequest(query={'id': job['id'], 'x': '500', 'y': '400', 'off': '[[0.02,0.01],[-0.01,0.02]]'})
            r.content_type = 'application/json'
            async def chunks2(n):
                yield names
            r.content = types.SimpleNamespace(iter_chunked=chunks2)
            got = body(run(self.cog.map_read(r)))
        self.assertEqual(got['labels'], 1)
        self.assertEqual(got['spot'], [505, 402])
        self.assertEqual(got['total'], 2)
        sent = []
        async def send(gid, cid, text, data=None, name=None):
            sent.append((text, data, name)); return True
        self.cog._map_send = send
        self.tell(job['id'], 'completed', 'Banner sweep done, 2 names read.')
        self.tick()
        self.assertTrue(any(n == 'banners.json' for _, _, n in sent))
        out = json.loads([d for _, d, n in sent if n == 'banners.json'][0])
        self.assertEqual(out['banners'][0][0], 'APX')
        m = self.cog._map_read(); m['state'] = 'completed'; self.cog._map_save(m)
        self.assertIsNone(poll('1.18.0'))         # only once

    def test_banner_sweep_resumes_from_the_cells_left(self):
        runs = [[5, 10, 14]]
        self.assertEqual(ron.cells_left(runs, {'11,5', '12,5'}), [[5, 10, 10], [5, 13, 14]])
        got = ron.covered_cells((500, 400), [[.02, .02], [-.02, .02]], (1200, 1920))
        self.assertIn('50,40', got)
        self.assertTrue(all(0 <= int(c.split(',')[0]) < 120 for c in got))

    def test_banner_names_are_read_from_tesseract_words(self):
        W = lambda t, l, tp=100, w=80, h=20: {'text': t, 'left': l, 'top': tp, 'width': w, 'height': h}
        got = ron.parse_labels([W('[APX]Alliance', 100), W('Banner', 190), W('Not', 100, 60), W('[nom]', 400, 300, 50),
                                W('Alliance', 455, 302), W('Farm', 540, 301), W('[HOT]R5ification', 700, 500)])
        self.assertEqual([(t, k) for t, k, *_ in got], [('APX', 'Banner'), ('nom', 'Farm')])
        items = []
        ron.merge_labels(items, [('APX', 'Banner', 600, 960 + ron.MAP_LABEL_LIFT * 1920)], (500, 400), [[.02, 0], [0, -.02]], (1200, 1920))
        ron.merge_labels(items, [('APX', 'Banner', 650, 960 + ron.MAP_LABEL_LIFT * 1920)], (500, 400), [[.02, 0], [0, -.02]], (1200, 1920))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0][4], 2)

    def test_updated_scanner_leaves_a_stopped_scan_alone(self):
        self.start(monitor=False)
        m = self.cog._map_read(); m['state'] = 'stopped'; self.cog._map_save(m)
        r = FakeRequest(); r.headers['User-Agent'] = 'ron-map-scan/1.1.0'
        self.assertIsNone(body(run(self.cog.map_next(r)))['job'])
        self.assertEqual(self.cog._map_read()['state'], 'stopped')

    def test_stop_and_restart_mid_scan(self):
        self.start(); self.pi_applies()
        ident = self.next()['id']
        self.tell(ident, 'running')
        self.cog = ron.RonBurgundyCog(self.bot)      # Railway restart
        ctx = FakeCtx(222)
        run(getattr(self.cog.ron_map_stop, 'callback', self.cog.ron_map_stop)(self.cog, ctx))
        self.assertEqual(self.tell(ident, 'running'), {'stop': True})
        self.tell(ident, 'failed', 'Stopped')
        self.assertEqual(self.sent(), ['**Map scan stopped.**'])
        self.assertTrue(self.pi_applies())

    def test_confirmed_switch_is_enough_without_waiting_for_the_full_report(self):
        self.start()
        job = next(j for j in self.jobs('monitor_control') if j['state'] == 'queued')
        self.sync({'id': 'done_map_quick1', 'kind': 'status', 'data': {'job_id': job['id'], 'status': 'completed'}})
        self.assertIsNotNone(self.next())

    def test_scanner_is_told_the_newest_version(self):
        self.assertRegex(body(run(self.cog.map_next(FakeRequest())))['latest'], r'^\d+\.\d+\.\d+$')

    def test_big_zip_becomes_a_private_link_and_expires(self):
        self.start(monitor=False)
        ident = self.next()['id']
        self.tell(ident, 'running')
        folder = self.cog._map_folder()
        name = 'map-' + 'a' * 40 + '.zip'
        (folder / name).write_bytes(b'z' * (ron.MAP_ATTACH_MAX + 1))
        m = self.cog._map_read()
        m['zip'] = {'name': name, 'ready': True, 'host': 'bot.example'}
        self.cog._map_save(m)
        self.tell(ident, 'completed', 'x')
        self.assertIn(f'https://bot.example/ron/map/file/{name}', self.sent()[-1])
        self.tick(60 * 24 * 2); self.assertTrue((folder / name).exists())
        self.tick(60 * 24 * 4); self.assertFalse((folder / name).exists())

    def test_needs_manage_server(self):
        self.caps(True); self.next()
        ctx = FakeCtx(222, manager=False)
        ctx.channel = types.SimpleNamespace(id=2220)
        run(getattr(self.cog.ron_prefix_map, 'callback', self.cog.ron_prefix_map)(self.cog, ctx))
        self.assertEqual(self.jobs('monitor_control'), [])

    def test_real_http_end_to_end(self):
        try:
            import numpy, PIL, aiohttp  # noqa: F401
            from tests import test_ron_map_scan as sim
        except (ImportError, unittest.SkipTest):
            self.skipTest('numpy, Pillow and aiohttp are needed')
        if not hasattr(aiohttp, 'ClientSession'):
            self.skipTest('real aiohttp is needed')
        self.start(monitor=False)
        posted = []

        async def send(text, **kw):
            posted.append((text, kw.get('file')))
        self.bot.channels[2220].send = send

        async def go():
            web = ron.web
            app = web.Application(client_max_size=96 * 1024)
            app.add_routes([web.get('/ron/map/next', self.cog.map_next), web.post('/ron/map/status', self.cog.map_status),
                            web.post('/ron/map/zip', self.cog.map_zip),
                            web.post('/ron/map/image', self.cog.map_image), web.get('/ron/map/file/{name}', self.cog.map_file)])
            runner = web.AppRunner(app); await runner.setup()
            site = web.TCPSite(runner, '127.0.0.1', 0); await site.start()
            sim.scan.ZIP_PART = 200_000                       # many parts
            sim.scan.HOTBOT = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}'
            os.environ['STATE_DIRECTORY'] = self.tmp.name

            def pi():
                hot = sim.scan.HotBot()
                hot.key = 'secret'
                job = hot.job()
                sim.scan.do_job(hot, job['id'], sim.FakeTablet(size=(1500, 1200)), lambda n: None)
                def get(path):
                    try:
                        with sim.scan.urllib.request.urlopen(sim.scan.HOTBOT + path) as r:
                            return r.status
                    except OSError as e:
                        return getattr(e, 'code', None)
                name = self.cog._map_read()['zip']['name']
                self.downloads = (get('/ron/map/file/' + name), get('/ron/map/file/map-' + '0' * 40 + '.zip'),
                                  get('/ron/map/file/..%2Fron_map_scan.json'), get('/ron/map/file/'),
                                  get('/ron/map/file/' + self.cog._map_read()['view']))
                hot.key = 'wrong'
                try:
                    hot.call('/ron/map/next')
                except Exception as e:
                    return getattr(e, 'code', None)
            try:
                return await asyncio.to_thread(pi)
            finally:
                await runner.cleanup()
        self.assertEqual(asyncio.run(go()), 401)
        posted = [p for p in posted if 'scanner updated to' not in p[0]]
        self.assertEqual(len(posted), 1)                      # one message, nothing along the way
        import io, zipfile
        with zipfile.ZipFile(io.BytesIO(posted[0][1].fp.read())) as z:
            self.assertIsNone(z.testzip())
            self.assertIn('map-whole.jpg', z.namelist())
        self.assertEqual(self.downloads, (200, 404, 404, 404, 200))
        self.assertIn('Map scan finished', posted[-1][0])


if __name__ == '__main__':
    unittest.main()
