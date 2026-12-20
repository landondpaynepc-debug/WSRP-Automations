import ast
from datetime import timedelta
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord


class BanPermissionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(Path("moderation.py").read_text(encoding="utf-8"))
        nodes = [node for node in tree.body if isinstance(node, (ast.Assign, ast.FunctionDef,
                                                                   ast.AsyncFunctionDef, ast.ClassDef))]
        self.ns = {"discord": discord, "re": re, "timedelta": timedelta, "LEDGER_TOPIC": "protected"}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "moderation.py", "exec"), self.ns)

    def message(self, command, role_ids, *, ban_permission=True, admin=False):
        permissions = SimpleNamespace(ban_members=ban_permission, administrator=admin, kick_members=True,
                                      moderate_members=True, manage_messages=True)
        author = SimpleNamespace(id=10, roles=[SimpleNamespace(id=i) for i in role_ids],
                                 guild_permissions=permissions, top_role=10)
        bot = SimpleNamespace(id=20, guild_permissions=SimpleNamespace(ban_members=True), top_role=20)
        target = SimpleNamespace(id=123456789012345678, top_role=1, mention="<@123456789012345678>")
        guild = SimpleNamespace(owner_id=30, me=bot, get_member=lambda _: target,
                                fetch_member=AsyncMock(return_value=target), ban=AsyncMock(), unban=AsyncMock())
        channel = SimpleNamespace(topic="", send=AsyncMock(), permissions_for=lambda _: permissions)
        return SimpleNamespace(content=command, author=author, guild=guild, channel=channel, delete=AsyncMock())

    async def test_each_selected_role_can_ban_and_unban(self):
        for role_id in (1584120232845254666, 1579407244787982388, 1579407241818415246):
            for command in ("$ban <@123456789012345678> reason", "$unban 123456789012345678 reason"):
                with self.subTest(role=role_id, command=command):
                    message = self.message(command, [role_id])
                    await self.ns["handle"](message, staff=False)
                    if command.startswith("$unban"):
                        message.guild.unban.assert_awaited_once()
                    else:
                        message.guild.ban.assert_awaited_once()
                        self.assertEqual(message.guild.ban.await_args.kwargs["delete_message_seconds"], 0)

    async def test_unlisted_staff_and_administrators_are_restricted(self):
        for command in ("$ban <@123456789012345678> reason", "$unban 123456789012345678 reason"):
            message = self.message(command, [], admin=True)
            await self.ns["handle"](message, staff=True)
            message.guild.ban.assert_not_awaited()
            message.guild.unban.assert_not_awaited()
            self.assertIn("designated", message.channel.send.await_args.args[0])

    async def test_role_alone_does_not_override_discord_ban_permission(self):
        message = self.message("$ban <@123456789012345678> reason", [1584120232845254666],
                               ban_permission=False)
        await self.ns["handle"](message, staff=False)
        message.guild.ban.assert_not_awaited()
        self.assertIn("Ban Members", message.channel.send.await_args.args[0])

    async def test_help_only_shows_ban_commands_to_authorized_roles(self):
        for role_ids, expected in (([], False), ([1584120232845254666], True)):
            message = self.message("$cmds", role_ids)
            panel = self.ns["help_panel"](message)
            text = " ".join(item.content for item in panel.walk_children()
                            if isinstance(item, discord.ui.TextDisplay))
            self.assertEqual("**$ban**" in text, expected)
            self.assertEqual("**$unban**" in text, expected)


if __name__ == "__main__":
    unittest.main()

