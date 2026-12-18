import ast
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import polls


class PollCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'WSRP')
        methods = [n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name in ('on_message', 'process_command')]
        self.ns = {'discord': discord, 'polls': polls, 'GUILD': 1, 'PHOTO_CHANNEL': 99,
                   'onboarding': SimpleNamespace(STAFF_GUILD=2), 'moderation': SimpleNamespace(COMMANDS={}),
                   'global_moderation': SimpleNamespace(GLOBAL_COMMANDS={}), 'SESSION_ART': {},
                   'TEAMS': {'staff': ('staff', 3, '')}, 'NO_PINGS': discord.AllowedMentions.none(),
                   'is_staff': lambda author, roles: author.staff}
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'bot.py', 'exec'), self.ns)
        self.channel = SimpleNamespace(id=5, send=AsyncMock())
        self.author = SimpleNamespace(id=12, bot=False, staff=True)
        self.message = SimpleNamespace(author=self.author, guild=SimpleNamespace(id=1), channel=self.channel,
                                       content='$poll', delete=AsyncMock(), attachments=[])

    async def test_command_is_recognized_and_deleted(self):
        client = SimpleNamespace(process_command=AsyncMock())
        await self.ns['on_message'](client, self.message)
        client.process_command.assert_awaited_once_with(self.message)
        self.message.delete.assert_awaited_once()

    async def test_staff_can_open_create_form(self):
        client = SimpleNamespace(poll_manager=SimpleNamespace(storage_error=None))
        await self.ns['process_command'](client, self.message)
        self.assertIsInstance(self.channel.send.await_args.kwargs['view'], polls.CreatePollView)

    async def test_nonstaff_cannot_create_polls(self):
        self.author.staff = False
        client = SimpleNamespace(poll_manager=SimpleNamespace(storage_error=None))
        await self.ns['process_command'](client, self.message)
        self.channel.send.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

