import unittest
import ast
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import onboarding
import discord


class OnboardingTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_is_restricted_to_staff_server(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        bot_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'WSRP')
        handler = next(node for node in bot_class.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'on_message')
        namespace = {'onboarding': onboarding, 'discord': discord, 'GUILD': 1579407108598669435, 'NO_PINGS': discord.AllowedMentions.none(), 'log': MagicMock()}
        exec(compile(ast.Module(body=[handler], type_ignores=[]), 'bot.py', 'exec'), namespace)
        handler = namespace['on_message']
        message = SimpleNamespace(author=SimpleNamespace(bot=False), guild=SimpleNamespace(id=onboarding.STAFF_GUILD), content='$onboarding', channel=SimpleNamespace(send=AsyncMock()), delete=AsyncMock())
        await handler(None, message)
        message.channel.send.assert_awaited_once()
        message.delete.assert_awaited_once()
        message.guild.id = 1
        message.channel.send.reset_mock()
        await handler(None, message)
        message.channel.send.assert_not_awaited()

    async def test_panel_sends_handbook_and_agreement_in_dm(self):
        interaction = SimpleNamespace(
            guild_id=onboarding.STAFF_GUILD,
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
            user=SimpleNamespace(send=AsyncMock()),
        )
        view = onboarding.OnboardingPanel()
        await view.children[0].callback(interaction)
        payload = interaction.user.send.await_args.kwargs
        self.assertEqual(len(payload['embeds']), 5)
        self.assertIsInstance(payload['view'], onboarding.AgreementView)
        interaction.followup.send.assert_awaited_once()

    async def test_other_server_cannot_start(self):
        interaction = SimpleNamespace(guild_id=1, response=SimpleNamespace(send_message=AsyncMock()), user=SimpleNamespace(send=AsyncMock()))
        await onboarding.OnboardingPanel().children[0].callback(interaction)
        interaction.user.send.assert_not_awaited()

    async def test_yes_assigns_only_missing_roles(self):
        all_ids = onboarding.ONBOARDING_ROLES + onboarding.MAIN_ONBOARDING_ROLES
        roles = [MagicMock() for _ in all_ids]
        for role in roles:
            role.__ge__.return_value = False
        member = SimpleNamespace(roles=[roles[0]], add_roles=AsyncMock())
        main_member = SimpleNamespace(roles=[], add_roles=AsyncMock())
        def guild_for(who):
            return SimpleNamespace(
            fetch_member=AsyncMock(return_value=who),
            get_role=lambda role_id: roles[all_ids.index(role_id)],
            me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_roles=True), top_role=MagicMock()),
        )
        guild = guild_for(member)
        main_guild = guild_for(main_member)
        interaction = SimpleNamespace(guild=None, user=SimpleNamespace(id=123), client=SimpleNamespace(get_guild=lambda x: guild if x == onboarding.STAFF_GUILD else main_guild), response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await onboarding.AgreementView().children[0].callback(interaction)
        member.add_roles.assert_awaited_once()
        self.assertEqual(member.add_roles.await_args.args, tuple(roles[1:3]))
        self.assertEqual(main_member.add_roles.await_args.args, tuple(roles[3:]))
        self.assertIn('added', interaction.followup.send.await_args.args[0])

    async def test_decline_never_assigns_roles(self):
        interaction = SimpleNamespace(guild=None, response=SimpleNamespace(send_message=AsyncMock()))
        await onboarding.AgreementView().children[1].callback(interaction)
        self.assertIn('no onboarding roles', interaction.response.send_message.await_args.args[0])

    async def test_missing_main_server_does_not_assign_staff_roles(self):
        roles = [MagicMock() for _ in onboarding.ONBOARDING_ROLES]
        for role in roles:
            role.__ge__.return_value = False
        member = SimpleNamespace(roles=[], add_roles=AsyncMock())
        staff = SimpleNamespace(fetch_member=AsyncMock(return_value=member), get_role=lambda role_id: roles[onboarding.ONBOARDING_ROLES.index(role_id)], me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_roles=True), top_role=MagicMock()))
        interaction = SimpleNamespace(guild=None, user=SimpleNamespace(id=123), client=SimpleNamespace(get_guild=lambda x: staff if x == onboarding.STAFF_GUILD else None), response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await onboarding.AgreementView().children[0].callback(interaction)
        member.add_roles.assert_not_awaited()
        self.assertIn('main server', interaction.followup.send.await_args.args[0])

    async def test_missing_role_does_not_assign_anything(self):
        member = SimpleNamespace(roles=[], add_roles=AsyncMock())
        guild = SimpleNamespace(fetch_member=AsyncMock(return_value=member), get_role=lambda _: None, me=SimpleNamespace(guild_permissions=SimpleNamespace(manage_roles=True), top_role=MagicMock()))
        interaction = SimpleNamespace(guild=None, user=SimpleNamespace(id=123), client=SimpleNamespace(get_guild=lambda _: guild), response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await onboarding.AgreementView().children[0].callback(interaction)
        member.add_roles.assert_not_awaited()
        self.assertIn('permissions', interaction.followup.send.await_args.args[0])


if __name__ == '__main__':
    unittest.main()

