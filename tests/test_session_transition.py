import ast
import asyncio
import logging
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord


class Channel:
    def __init__(self, channel_id):
        self.id = channel_id
        self.last_message_id = None
        self.send = AsyncMock()


class TransitionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        handler = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'change_session')
        self.calls = []
        self.session = Channel(12)
        self.command_channel = Channel(13)
        self.guild = SimpleNamespace(get_channel=lambda _: self.session, text_channels=[], chunked=True)
        self.message = SimpleNamespace(id=99, guild=self.guild, channel=self.command_channel)
        async def deliver(*args, **kwargs):
            self.calls.append('panel')
        async def lock(*args):
            self.calls.append('lock')
            return 22, 0
        async def unlock(*args):
            self.calls.append('unlock')
            return 0, 0
        async def shutdown():
            self.calls.append('shutdown')
            return None
        self.locks = SimpleNamespace(lock_channels=AsyncMock(side_effect=lock), unlock_channels=AsyncMock(side_effect=unlock))
        self.ns = {'SESSION_CHANNEL': 12, 'vote_lock': asyncio.Lock(), 'last_vote_channel': None, 'latest_event': AsyncMock(return_value=(None, None, [])), 'shutdown_game': AsyncMock(side_effect=shutdown), 'discord': discord, 'VOTE_PING_ROLES': (), 'NO_PINGS': discord.AllowedMentions.none(), 'announcement_view': lambda *a, **k: object(), 'deliver_panel': AsyncMock(side_effect=deliver), 'voice_session_lock': self.locks, 'log': logging.getLogger('session-test')}
        exec(compile(ast.Module(body=[handler], type_ignores=[]), 'bot.py', 'exec'), self.ns)
        recovery = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'reconcile_session_voice')
        exec(compile(ast.Module(body=[recovery], type_ignores=[]), 'bot.py', 'exec'), self.ns)

    async def test_shutdown_posts_panel_before_lock(self):
        await self.ns['change_session'](self.message, '$ssd')
        self.assertEqual(self.calls, ['panel', 'lock', 'shutdown'])
        self.locks.unlock_channels.assert_not_awaited()

    async def test_startup_posts_panel_before_unlock(self):
        await self.ns['change_session'](self.message, '$ssu')
        self.assertEqual(self.calls, ['panel', 'unlock'])
        self.locks.lock_channels.assert_not_awaited()

    async def test_no_permission_changes_if_panel_fails(self):
        self.ns['deliver_panel'].side_effect = OSError('send failed')
        with self.assertRaises(OSError):
            await self.ns['change_session'](self.message, '$ssd')
        self.locks.lock_channels.assert_not_awaited()
        self.locks.unlock_channels.assert_not_awaited()
        self.ns['shutdown_game'].assert_not_awaited()

    async def test_panel_is_sent_even_if_history_is_unavailable(self):
        self.ns['latest_event'].side_effect = ValueError('history unavailable')
        await self.ns['change_session'](self.message, '$ssu')
        self.assertEqual(self.calls, ['panel', 'unlock'])

    async def test_staff_are_warned_if_lock_fails(self):
        self.locks.lock_channels.return_value = (22, 2)
        self.locks.lock_channels.side_effect = None
        await self.ns['change_session'](self.message, '$ssd')
        self.assertIn('Could not lock 2', self.command_channel.send.await_args.args[0])

    async def test_recovery_reapplies_the_latest_shutdown_after_restart(self):
        self.ns['latest_event'].return_value = (object(), '$ssd', [])
        await self.ns['reconcile_session_voice'](self.guild)
        self.locks.lock_channels.assert_awaited_once_with(self.guild)
        self.locks.unlock_channels.assert_not_awaited()

    async def test_recovery_respects_the_latest_startup(self):
        self.ns['latest_event'].return_value = (object(), '$ssu', [])
        await self.ns['reconcile_session_voice'](self.guild)
        self.locks.unlock_channels.assert_awaited_once_with(self.guild)
        self.locks.lock_channels.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

