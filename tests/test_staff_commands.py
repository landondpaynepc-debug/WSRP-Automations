import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import staff_commands as staff


class Role:
    def __init__(self, role_id, position, *, managed=False, default=False):
        self.id, self.position, self.managed, self.default = role_id, position, managed, default
        self.mention = f'<@&{role_id}>'

    def is_default(self):
        return self.default

    def __ge__(self, other):
        return self.position >= other.position


class StaffCommandTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.role = Role(9, 3)
        self.actor = SimpleNamespace(id=1, mention='<@1>', top_role=Role(8, 10), guild_permissions=SimpleNamespace(manage_roles=True))
        self.member = SimpleNamespace(id=2, mention='<@2>', roles=[], top_role=Role(7, 1), add_roles=AsyncMock())
        self.guild = SimpleNamespace(id=staff.STAFF_GUILD, owner_id=100, me=SimpleNamespace(top_role=Role(6, 20), guild_permissions=SimpleNamespace(manage_roles=True)))
        self.channel = SimpleNamespace(send=AsyncMock(return_value=SimpleNamespace(jump_url='https://example.com/post')))
        self.interaction = SimpleNamespace(guild_id=staff.STAFF_GUILD, guild=self.guild, user=self.actor, channel=self.channel,
                                           response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
                                           followup=SimpleNamespace(send=AsyncMock()))

    async def test_promotion_adds_selected_role_then_posts_banner(self):
        with patch.object(staff, 'can_manage', return_value=True):
            await staff.promote(self.interaction, self.member, self.role, 'Excellent work', None, '4-12')
        self.member.add_roles.assert_awaited_once()
        self.assertEqual(self.member.add_roles.await_args.args, (self.role,))
        self.channel.send.assert_awaited_once()
        view = self.channel.send.await_args.kwargs['view']
        gallery = next(item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), staff.PROMOTION_BANNER)
        self.assertFalse(self.channel.send.await_args.kwargs['allowed_mentions'].everyone)

    async def test_rejects_promotion_to_role_above_actor(self):
        self.role.position = 11
        with patch.object(staff, 'can_manage', return_value=True):
            await staff.promote(self.interaction, self.member, self.role, 'Reason')
        self.member.add_roles.assert_not_awaited()
        self.channel.send.assert_not_awaited()
        self.assertIn('below', self.interaction.response.send_message.await_args.args[0])

    async def test_cannot_use_outside_staff_or_without_permissions(self):
        await staff.promote(self.interaction, self.member, self.role, 'Reason')
        self.member.add_roles.assert_not_awaited()
        self.channel.send.assert_not_awaited()

    async def test_infraction_posts_information_without_changing_roles(self):
        with patch.object(staff, 'can_manage', return_value=True):
            await staff.infract(self.interaction, self.member, 'Warning', 'Reason')
        self.member.add_roles.assert_not_awaited()
        self.channel.send.assert_awaited_once()
        view = self.channel.send.await_args.kwargs['view']
        gallery = next(item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), staff.INFRACTION_BANNER)

    async def test_role_is_not_removed_if_announcement_fails(self):
        self.channel.send.side_effect = ValueError('cannot send')
        with patch.object(staff, 'can_manage', return_value=True):
            await staff.promote(self.interaction, self.member, self.role, 'Reason')
        self.member.add_roles.assert_awaited_once()
        self.assertIn('role was added', self.interaction.followup.send.await_args.args[0])

    async def test_registers_individual_commands_only_in_staff_server(self):
        real = discord.Client(intents=discord.Intents.none())
        tree = discord.app_commands.CommandTree(real)
        http = SimpleNamespace(upsert_guild_command=AsyncMock())
        await staff.register(SimpleNamespace(application_id=123, http=http), tree)
        self.assertEqual(http.upsert_guild_command.await_count, 2)
        self.assertEqual({call.args[2]['name'] for call in http.upsert_guild_command.await_args_list}, {'promote', 'infract'})
        self.assertTrue(all(call.args[1] == staff.STAFF_GUILD for call in http.upsert_guild_command.await_args_list))
        self.assertTrue(all(int(call.args[2]['default_member_permissions']) == discord.Permissions(manage_roles=True).value for call in http.upsert_guild_command.await_args_list))


if __name__ == '__main__':
    unittest.main()

