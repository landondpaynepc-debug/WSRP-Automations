import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import membercount


class MemberCountTests(unittest.IsolatedAsyncioTestCase):
    def test_summary_formats_server_counts(self):
        guild = SimpleNamespace(name='Carolina Roleplay', icon=SimpleNamespace(url='https://example.com/icon.png'),
                                member_count=1234, premium_subscription_count=1, premium_tier=1)
        fresh = SimpleNamespace(approximate_presence_count=230, premium_subscription_count=58, premium_tier=3)
        embed = membercount.make_embed(guild, fresh)
        self.assertEqual(embed.author.name, 'Carolina Roleplay')
        self.assertEqual(embed.author.icon_url, 'https://example.com/icon.png')
        self.assertEqual([(field.name, field.value, field.inline) for field in embed.fields], [
            ('Member Count', '1,234', True), ('Online Members', '~230', True), ('Server Boosts', '58 (Level 3)', True)])

    def test_missing_online_data_is_not_shown_as_zero(self):
        guild = SimpleNamespace(name='Server', icon=None, member_count=5, premium_subscription_count=0, premium_tier=0, chunked=False)
        embed = membercount.make_embed(guild, None, has_presence_intent=False)
        self.assertEqual(embed.fields[1].value, 'Unavailable')
        self.assertEqual(embed.fields[2].value, '0 (Level 0)')

    def test_presence_fallback_and_approximate_member_count(self):
        guild = SimpleNamespace(name='Server', icon=None, member_count=None, premium_subscription_count=None,
                                premium_tier=None, chunked=True,
                                members=[SimpleNamespace(status=discord.Status.online), SimpleNamespace(status=discord.Status.offline), SimpleNamespace(status=discord.Status.idle)])
        fresh = SimpleNamespace(approximate_member_count=22, approximate_presence_count=None,
                                premium_subscription_count=None, premium_tier=None)
        embed = membercount.make_embed(guild, fresh, has_presence_intent=True)
        self.assertEqual(embed.fields[0].value, '~22')
        self.assertEqual(embed.fields[1].value, '2')
        self.assertEqual(embed.fields[2].value, 'Unavailable')

    async def test_slash_response_fetches_counts_and_posts_embed(self):
        guild = SimpleNamespace(id=123, name='Server', icon=None, member_count=10, premium_subscription_count=2, premium_tier=1)
        fresh = SimpleNamespace(approximate_presence_count=5, premium_subscription_count=2, premium_tier=1)
        client = SimpleNamespace(fetch_guild=AsyncMock(return_value=fresh), intents=SimpleNamespace(presences=False))
        interaction = SimpleNamespace(guild=guild, client=client, response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await membercount.show(interaction)
        client.fetch_guild.assert_awaited_once_with(123, with_counts=True)
        interaction.response.defer.assert_awaited_once()
        self.assertEqual(interaction.followup.send.await_args.kwargs['embed'].fields[1].value, '~5')

    async def test_slash_command_payload_is_valid(self):
        client = discord.Client(intents=discord.Intents.none())
        tree = discord.app_commands.CommandTree(client)
        command = discord.app_commands.Command(name='membercount', description='Show member, online, and boost counts.', callback=membercount.show)
        tree.add_command(command, guild=discord.Object(id=123))
        self.assertEqual(command.to_dict(tree)['name'], 'membercount')
        self.assertEqual(command.to_dict(tree)['options'], [])


if __name__ == '__main__':
    unittest.main()

