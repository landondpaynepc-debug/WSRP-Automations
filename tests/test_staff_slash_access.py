import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord


class StaffSlashAccessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        nodes = [node for node in tree.body
                 if (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and
                     target.id == "STAFF_SLASH_ROLES" for target in node.targets))
                 or (isinstance(node, ast.ClassDef) and node.name == "StaffCommandTree")]
        namespace = {"discord": discord, "onboarding": SimpleNamespace(STAFF_GUILD=123)}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), namespace)
        self.tree = object.__new__(namespace["StaffCommandTree"])

    def interaction(self, guild_id, roles=(), *, command_type=1, interaction_type=discord.InteractionType.application_command):
        return SimpleNamespace(guild_id=guild_id, data={"type": command_type}, type=interaction_type,
            user=SimpleNamespace(roles=[SimpleNamespace(id=role) for role in roles]),
            response=SimpleNamespace(send_message=AsyncMock(), autocomplete=AsyncMock()))

    async def test_each_role_can_use_staff_server_slash_commands(self):
        for role in (1583264037368635492, 1583264042871427113, 1583264042707853473, 1583264047816507462):
            interaction = self.interaction(123, [role])
            self.assertTrue(await self.tree.interaction_check(interaction))
            interaction.response.send_message.assert_not_awaited()

    async def test_other_staff_server_users_are_denied_privately(self):
        interaction = self.interaction(123, [999])
        self.assertFalse(await self.tree.interaction_check(interaction))
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

    async def test_other_servers_and_context_menus_are_unaffected(self):
        for interaction in (self.interaction(456), self.interaction(None), self.interaction(123, command_type=2)):
            self.assertTrue(await self.tree.interaction_check(interaction))
            interaction.response.send_message.assert_not_awaited()

    async def test_autocomplete_denial_uses_correct_response(self):
        interaction = self.interaction(123, interaction_type=discord.InteractionType.autocomplete)
        self.assertFalse(await self.tree.interaction_check(interaction))
        interaction.response.autocomplete.assert_awaited_once_with([])


if __name__ == "__main__":
    unittest.main()

