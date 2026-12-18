import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import polls


class PollTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path.cwd() / f'poll-test-{uuid.uuid4().hex}.json'
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))
        self.addCleanup(lambda: self.path.with_name(self.path.name + '.tmp').unlink(missing_ok=True))
        path_patch = patch.object(polls, 'STATE_PATH', self.path)
        path_patch.start()
        self.addCleanup(path_patch.stop)
        self.client = SimpleNamespace(wait_until_ready=AsyncMock(), add_view=MagicMock(), get_channel=MagicMock())
        self.manager = polls.PollManager(self.client)
        self.message = SimpleNamespace(id=777, jump_url='https://example.com/poll', edit=AsyncMock())
        self.channel = SimpleNamespace(id=456, guild=SimpleNamespace(id=123), send=AsyncMock(return_value=self.message))

    async def asyncTearDown(self):
        await self.manager.stop()

    def test_form_accepts_two_to_five_nonempty_answers_and_durations(self):
        name, question, answers, seconds = polls.parse_form(' Carolina Polls ', ' Your choice? ', 'Yes\n\nNo\nMaybe', '1m')
        self.assertEqual((name, question, answers, seconds), ('Carolina Polls', 'Your choice?', ['Yes', 'No', 'Maybe'], 60))
        self.assertEqual(polls.duration_seconds('1d'), 86400)
        self.assertEqual(len(polls.parse_form('Name', 'Question', '1\n2\n3\n4\n5', '2h')[2]), 5)
        for invalid in ('one', '1\n2\n3\n4\n5\n6', 'Yes\nyes'):
            with self.assertRaises(ValueError):
                polls.parse_form('Name', 'Question', invalid, '1m')
        for invalid in ('0m', '1x', '366d'):
            with self.assertRaises(ValueError):
                polls.duration_seconds(invalid)

    async def test_create_mentions_only_requested_role_and_saves(self):
        await self.manager.create(self.channel, 'Carolina Polls', 'Which?', ['Yes', 'No'], 3600)
        payload = self.channel.send.await_args.kwargs
        self.assertEqual(payload['content'], f'<@&{polls.POLL_ROLE}>')
        self.assertFalse(payload['allowed_mentions'].everyone)
        self.assertFalse(payload['allowed_mentions'].users)
        self.assertEqual([role.id for role in payload['allowed_mentions'].roles], [polls.POLL_ROLE])
        self.assertEqual(len(payload['view'].children), 2)
        self.assertTrue(all(button.style == discord.ButtonStyle.secondary for button in payload['view'].children))
        self.assertEqual(next(iter(self.manager.polls.values()))['message_id'], 777)
        self.assertTrue(self.path.exists())

    async def test_only_command_author_can_open_form(self):
        view = polls.CreatePollView(self.manager, 9, self.channel)
        other = SimpleNamespace(user=SimpleNamespace(id=10), response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock()))
        await view.children[0].callback(other)
        other.response.send_modal.assert_not_awaited()
        owner = SimpleNamespace(user=SimpleNamespace(id=9), message=self.message,
                                response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock()))
        await view.children[0].callback(owner)
        self.assertIsInstance(owner.response.send_modal.await_args.args[0], polls.PollModal)

    async def test_restored_view_is_persistent(self):
        await self.manager.create(self.channel, 'Name', 'Question', ['One', 'Two', 'Three', 'Four', 'Five'], 3600)
        poll_id, data = next(iter(self.manager.polls.items()))
        view = polls.PollView(self.manager, poll_id, data)
        self.assertTrue(view.is_persistent())
        self.assertEqual(len({button.custom_id for button in view.children}), 5)

    async def test_votes_are_saved_and_can_be_changed_without_duplicates(self):
        await self.manager.create(self.channel, 'Name', 'Question', ['Yes', 'No'], 3600)
        poll_id = next(iter(self.manager.polls))
        interaction = SimpleNamespace(guild_id=123, channel_id=456, message=self.message, user=SimpleNamespace(id=9),
                                      response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await self.manager.vote(interaction, poll_id, 0)
        await self.manager.vote(interaction, poll_id, 1)
        poll = self.manager.polls[poll_id]
        self.assertEqual(poll['votes'], {'9': 1})
        fields = self.message.edit.await_args.kwargs['embed'].fields
        self.assertIn('0', fields[0].value)
        self.assertIn('1', fields[1].value)
        restored = polls.PollManager(self.client)
        restored.start()
        try:
            self.assertEqual(restored.polls[poll_id]['votes'], {'9': 1})
            self.client.add_view.assert_called()
        finally:
            await restored.stop()

    async def test_expired_poll_disables_buttons_and_rejects_votes(self):
        await self.manager.create(self.channel, 'Name', 'Question', ['Yes', 'No'], 3600)
        poll_id = next(iter(self.manager.polls))
        for task in list(self.manager.tasks):
            task.cancel()
        await self.manager.stop()
        self.manager.polls[poll_id]['ends_at'] = int(time.time()) - 1
        self.channel.fetch_message = AsyncMock(return_value=self.message)
        self.client.get_channel.return_value = self.channel
        await self.manager.expire(poll_id)
        self.assertTrue(self.manager.polls[poll_id]['closed'])
        self.assertTrue(all(button.disabled for button in self.message.edit.await_args.kwargs['view'].children))
        interaction = SimpleNamespace(guild_id=123, channel_id=456, message=self.message, user=SimpleNamespace(id=9),
                                      response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await self.manager.vote(interaction, poll_id, 0)
        self.assertIn('ended', interaction.followup.send.await_args.args[0])
        self.assertEqual(self.manager.polls[poll_id]['votes'], {})

    async def test_cannot_publish_if_poll_storage_fails(self):
        with patch.object(self.manager, 'save', side_effect=OSError('disk unavailable')):
            with self.assertRaises(OSError):
                await self.manager.create(self.channel, 'Name', 'Question', ['Yes', 'No'], 3600)
        self.channel.send.assert_not_awaited()
        self.assertEqual(self.manager.polls, {})


if __name__ == '__main__':
    unittest.main()

