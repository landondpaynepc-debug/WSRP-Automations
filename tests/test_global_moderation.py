import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord

from global_moderation import MANAGEMENT_ROLES, SERVER_IDS, apply_to_server, handle, permitted


def missing():
    return discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                            {"message": "Unknown", "code": 10007})


def fake_guild():
    bot = SimpleNamespace(guild_permissions=SimpleNamespace(ban_members=True), top_role=100)
    guild = SimpleNamespace(owner_id=999, me=bot, get_member=Mock(return_value=None),
                            fetch_member=AsyncMock(side_effect=missing()),
                            fetch_ban=AsyncMock(side_effect=missing()),
                            ban=AsyncMock(), unban=AsyncMock())
    return guild


class GlobalBanTests(unittest.IsolatedAsyncioTestCase):
    def test_scope_and_permissions(self):
        self.assertEqual(len(SERVER_IDS), 7)
        self.assertIn(("Carolina Operations", 1583263987909263362), SERVER_IDS)
        manager = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False, ban_members=True),
                                  roles=[SimpleNamespace(id=next(iter(MANAGEMENT_ROLES)))])
        self.assertTrue(permitted(manager))
        manager.guild_permissions.ban_members = False
        self.assertFalse(permitted(manager))
        self.assertTrue(permitted(SimpleNamespace(
            guild_permissions=SimpleNamespace(administrator=True, ban_members=False), roles=[])))

    async def test_bans_absent_user_without_deleting_messages(self):
        guild = fake_guild()
        result = await apply_to_server(guild, 5, 6, 1000, False, "reason")
        self.assertEqual(result, "Banned.")
        self.assertEqual(guild.ban.await_args.kwargs["delete_message_seconds"], 0)
        self.assertEqual(guild.ban.await_args.args[0].id, 1000)

    async def test_existing_ban_is_preserved(self):
        guild = fake_guild()
        guild.fetch_ban.side_effect = None
        self.assertEqual(await apply_to_server(guild, 5, 6, 1000, False, "reason"), "Already banned.")
        guild.ban.assert_not_awaited()

    async def test_protected_target_or_higher_role_is_not_banned(self):
        guild = fake_guild()
        self.assertIn("Protected", await apply_to_server(guild, 5, 6, 999, False, "reason"))
        target = SimpleNamespace(top_role=100)
        guild.get_member.return_value = target
        self.assertIn("role", await apply_to_server(guild, 5, 6, 1000, False, "reason"))
        guild.ban.assert_not_awaited()

    async def test_moderator_role_hierarchy_applies(self):
        guild = fake_guild()
        target = SimpleNamespace(id=1000, top_role=50)
        actor = SimpleNamespace(id=6, top_role=50)
        guild.get_member.side_effect = lambda member_id: target if member_id == 1000 else actor
        self.assertIn("moderator", await apply_to_server(guild, 5, 6, 1000, False, "reason"))
        guild.ban.assert_not_awaited()

    async def test_unban_and_not_banned(self):
        guild = fake_guild()
        self.assertEqual(await apply_to_server(guild, 5, 6, 1000, True, "reason"), "Unbanned.")
        guild.unban.side_effect = missing()
        self.assertEqual(await apply_to_server(guild, 5, 6, 1000, True, "reason"), "Not banned.")

    async def test_unauthorized_and_missing_reason_do_not_act(self):
        guild = fake_guild()
        author = SimpleNamespace(id=6, roles=[],
                                 guild_permissions=SimpleNamespace(administrator=False, ban_members=False))
        message = SimpleNamespace(author=author, content="$globalban 123456789012345",
                                  channel=SimpleNamespace(send=AsyncMock()))
        client = SimpleNamespace(user=SimpleNamespace(id=5), get_guild=Mock(return_value=guild))
        await handle(message, client)
        client.get_guild.assert_not_called()
        author.guild_permissions.administrator = True
        await handle(message, client)
        client.get_guild.assert_not_called()
        self.assertIn("Usage", message.channel.send.await_args.args[0])


if __name__ == "__main__":
    unittest.main()
