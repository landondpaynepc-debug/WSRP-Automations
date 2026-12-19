import ast
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord


class AvoraTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))
                 and node.name in ('unwhitelisted_rules', 'whitelisted_panel', 'AvoraRulesButton', 'AvoraPanel')]
        self.ns = {'discord': discord, 'GUILD': 1, 'NO_PINGS': discord.AllowedMentions.none(),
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
                        'is_staff': lambda author, role_ids: author.staff})
        exec(compile(ast.Module(body=methods, type_ignores=[]), 'bot.py', 'exec'), self.ns)

    async def test_panel_has_banner_link_and_persistent_rules_button(self):
        panel = self.ns['AvoraPanel']()
        self.assertTrue(panel.is_persistent())
        items = list(panel.walk_children())
        gallery = next(item for item in items if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), self.ns['AVORA_BANNER'])
        buttons = [item for item in items if isinstance(item, discord.ui.Button)]
        self.assertEqual(len(buttons), 2)
        self.assertEqual(buttons[0].url, self.ns['AVORA_URL'])
        self.assertEqual(buttons[1].custom_id, 'carolina:avora:regulations:v1')

    async def test_rules_are_private_and_match_existing_panel(self):
        interaction = SimpleNamespace(guild_id=1, response=SimpleNamespace(send_message=AsyncMock()))
        await self.ns['AvoraRulesButton']().callback(interaction)
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs['ephemeral'])
        embed = kwargs['embed']
        self.assertEqual(embed.title, 'Unwhitelisted Regulations')
        self.assertNotIn('## Unwhitelisted Regulations', embed.description)
        self.assertIn('4##', embed.description)
        self.assertIn('Fire Department Regulations', embed.description)
        panel = self.ns['whitelisted_panel']()
        rules = next(item.content for item in panel.walk_children()
                     if isinstance(item, discord.ui.TextDisplay) and item.content.startswith('## Unwhitelisted'))
        self.assertEqual(rules, '## Unwhitelisted Regulations\n' + embed.description)

    async def test_button_does_not_serve_other_servers(self):
        interaction = SimpleNamespace(guild_id=2, response=SimpleNamespace(send_message=AsyncMock()))
        await self.ns['AvoraRulesButton']().callback(interaction)
        self.assertIn('Carolina Roleplay server', interaction.response.send_message.await_args.args[0])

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
        message = SimpleNamespace(content='$avora', author=SimpleNamespace(staff=False), channel=channel)
        await self.ns['process_command'](SimpleNamespace(), message)
        channel.send.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

