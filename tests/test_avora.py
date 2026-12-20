import ast
import logging
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord


class AvoraTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
                 and node.name in ('unwhitelisted_rules', 'whitelisted_panel', 'AvoraPanel')]
        self.ns = {'discord': discord, 'GUILD': 1, 'NO_PINGS': discord.AllowedMentions.none(),
                   'AVORA_DEPARTMENT_GUILDS': {10, 11, 12, 13, 14},
                   'CMPD_GUILD': 12, 'CMPD_AVORA_BANNER': 'https://example.com/cmpd.png',
                   'WHITELISTED_BANNER': 'https://example.com/rules.webp',
                   'AVORA_BANNER': 'https://example.com/avora.webp',
                   'AVORA_URL': 'https://avorabot.online/panel/76dd6f88-57c1-4162-8656-da75b409f13f'}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'bot.py', 'exec'), self.ns)
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'WSRP')
        methods = [node for node in cls.body if isinstance(node, ast.AsyncFunctionDef)
                   and node.name in ('on_message', 'process_command')]
        self.ns.update({'PHOTO_CHANNEL': 99, 'onboarding': SimpleNamespace(STAFF_GUILD=2),
                        'moderation': SimpleNamespace(COMMANDS={}), 'global_moderation': SimpleNamespace(GLOBAL_COMMANDS={}),
                        'SESSION_ART': {}, 'TEAMS': {'staff': ('staff', 3, '')},
                        'STAFF_COMMAND_ROLES': {3},
                        'is_staff': lambda author, role_ids: author.staff})
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'bot.py', 'exec'), self.ns)
        refresher = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                         and node.name == 'refresh_legacy_community_panels')
        self.ns.update({'departments_panel': lambda: None, 'boutique_panel': lambda: None,
                        'log': logging.getLogger('avora-test')})
        exec(compile(ast.Module(body=[refresher], type_ignores=[]), 'bot.py', 'exec'), self.ns)

    async def test_panel_has_banner_and_both_links(self):
        panel = self.ns['AvoraPanel']()
        self.assertTrue(panel.is_persistent())
        items = list(panel.walk_children())
        gallery = next(item for item in items if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), self.ns['AVORA_BANNER'])
        buttons = [item for item in items if isinstance(item, discord.ui.Button)]
        self.assertEqual(len(buttons), 2)
        self.assertEqual(buttons[0].url, self.ns['AVORA_URL'])
        self.assertEqual(buttons[1].label, 'Department Website')
        self.assertEqual(buttons[1].url, 'https://avorabot.online/carolina#department')

    async def test_cmpd_has_its_own_banner(self):
        for guild_id, expected in ((12, self.ns['CMPD_AVORA_BANNER']), (1, self.ns['AVORA_BANNER']),
                                   (10, self.ns['AVORA_BANNER'])):
            with self.subTest(guild_id=guild_id):
                panel = self.ns['AvoraPanel'](guild_id)
                gallery = next(item for item in panel.walk_children() if isinstance(item, discord.ui.MediaGallery))
                self.assertEqual(str(gallery.items[0].media.url), expected)

    async def test_existing_panel_is_refreshed_without_regulations_button(self):
        from discord.components import _component_factory
        old = self.ns['AvoraPanel']()
        row = next(item for item in old.walk_children() if isinstance(item, discord.ui.ActionRow))
        row.add_item(discord.ui.Button(label='Unwhitelisted Regulations', style=discord.ButtonStyle.secondary,
                                       custom_id='carolina:avora:regulations:v1'))
        post = SimpleNamespace(author=SimpleNamespace(id=7),
                               components=[_component_factory(part) for part in old.to_components()], edit=AsyncMock())
        async def history(**kwargs):
            yield post
        channel = SimpleNamespace(topic='', permissions_for=lambda _: SimpleNamespace(view_channel=True, read_message_history=True),
                                  history=history)
        guild = SimpleNamespace(id=1, text_channels=[channel], me=SimpleNamespace(id=7))
        await self.ns['refresh_legacy_community_panels'](guild)
        updated = post.edit.await_args.kwargs['view']
        buttons = [item for item in updated.walk_children() if isinstance(item, discord.ui.Button)]
        self.assertEqual(len(buttons), 2)
        self.assertEqual(buttons[0].url, self.ns['AVORA_URL'])
        self.assertEqual(buttons[1].url, 'https://avorabot.online/carolina#department')

    async def test_existing_cmpd_panel_gets_cmpd_banner(self):
        from discord.components import _component_factory
        old = self.ns['AvoraPanel']()
        post = SimpleNamespace(author=SimpleNamespace(id=7),
                               components=[_component_factory(part) for part in old.to_components()], edit=AsyncMock())
        async def history(**kwargs):
            yield post
        channel = SimpleNamespace(topic='', permissions_for=lambda _: SimpleNamespace(view_channel=True, read_message_history=True),
                                  history=history)
        guild = SimpleNamespace(id=12, text_channels=[channel], me=SimpleNamespace(id=7))
        await self.ns['refresh_legacy_community_panels'](guild)
        view = post.edit.await_args.kwargs['view']
        gallery = next(item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), self.ns['CMPD_AVORA_BANNER'])

    async def test_avora_command_is_recognized_and_staff_can_post(self):
        channel = SimpleNamespace(id=5, send=AsyncMock())
        author = SimpleNamespace(id=4, bot=False, staff=True)
        message = SimpleNamespace(content='$avora', author=author, channel=channel, guild=SimpleNamespace(id=1),
                                  attachments=[], delete=AsyncMock())
        client = SimpleNamespace(process_command=AsyncMock())
        await self.ns['on_message'](client, message)
        client.process_command.assert_awaited_once_with(message)
        message.delete.assert_awaited_once()
        await self.ns['process_command'](client, message)
        self.assertIsInstance(channel.send.await_args.kwargs['view'], self.ns['AvoraPanel'])

    async def test_nonstaff_cannot_post_panel(self):
        channel = SimpleNamespace(id=5, send=AsyncMock())
        message = SimpleNamespace(content='$avora', author=SimpleNamespace(staff=False), channel=channel,
                                  guild=SimpleNamespace(id=1))
        await self.ns['process_command'](SimpleNamespace(), message)
        channel.send.assert_not_awaited()

    async def test_department_staff_can_post_in_each_department(self):
        for guild_id in self.ns['AVORA_DEPARTMENT_GUILDS']:
            with self.subTest(guild_id=guild_id):
                channel = SimpleNamespace(id=5, send=AsyncMock())
                permissions = SimpleNamespace(administrator=False, manage_guild=False, manage_channels=True)
                author = SimpleNamespace(bot=False, guild_permissions=permissions)
                message = SimpleNamespace(content='$avora', author=author, channel=channel,
                                          guild=SimpleNamespace(id=guild_id), delete=AsyncMock())
                client = SimpleNamespace(process_command=lambda msg: self.ns['process_command'](None, msg))
                await self.ns['on_message'](client, message)
                self.assertIsInstance(channel.send.await_args.kwargs['view'], self.ns['AvoraPanel'])
                message.delete.assert_awaited_once()

    async def test_department_nonstaff_and_unrelated_servers_cannot_post(self):
        for guild_id, permissions in ((10, SimpleNamespace(administrator=False, manage_guild=False, manage_channels=False)),
                                      (99, SimpleNamespace(administrator=True, manage_guild=True, manage_channels=True))):
            with self.subTest(guild_id=guild_id):
                channel = SimpleNamespace(id=5, send=AsyncMock())
                author = SimpleNamespace(bot=False, guild_permissions=permissions)
                message = SimpleNamespace(content='$avora', author=author, channel=channel,
                                          guild=SimpleNamespace(id=guild_id), delete=AsyncMock())
                client = SimpleNamespace(process_command=lambda msg: self.ns['process_command'](None, msg))
                await self.ns['on_message'](client, message)
                channel.send.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

