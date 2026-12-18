import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import career


class CareerTests(unittest.IsolatedAsyncioTestCase):
    async def test_panel_and_review_buttons_persist(self):
        panel = career.CareerPanel()
        self.assertTrue(panel.is_persistent())
        self.assertTrue(career.ReviewView().is_persistent())
        self.assertTrue(panel.to_components())

    async def test_all_questions_are_sent_and_submitted_privately(self):
        dm = SimpleNamespace(id=77, send=AsyncMock())
        user = SimpleNamespace(id=88, mention='<@88>', create_dm=AsyncMock(return_value=dm))
        answers = [SimpleNamespace(author=SimpleNamespace(id=88), guild=None, channel=dm, content=f'Answer {i}') for i in range(1, 14)]
        destination = SimpleNamespace(send=AsyncMock())
        client = SimpleNamespace(wait_for=AsyncMock(side_effect=answers))
        interaction = SimpleNamespace(guild_id=career.MAIN_GUILD, user=user, client=client, response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        with patch.object(career, 'review_destination', AsyncMock(return_value=destination)):
            await career.ApplyButton().callback(interaction)
        self.assertEqual(client.wait_for.await_count, 13)
        self.assertEqual(dm.send.await_count, 15)
        self.assertTrue(all(call.kwargs.get('embed') is not None for call in dm.send.await_args_list))
        self.assertEqual(destination.send.await_count, 1)
        self.assertEqual(len(destination.send.await_args.kwargs['embed'].fields), 13)
        self.assertNotIn('file', destination.send.await_args.kwargs)
        self.assertIsInstance(destination.send.await_args.kwargs['view'], career.ReviewView)
        self.assertNotIn(user.id, career.active_applicants)

    async def test_reviewer_role_required(self):
        interaction = SimpleNamespace(guild=object(), channel_id=career.REVIEW_CHANNEL, user=SimpleNamespace(roles=[]), response=SimpleNamespace(send_message=AsyncMock()))
        await career.decide(interaction, True)
        interaction.response.send_message.assert_awaited_once()

    async def test_accept_sends_invite_and_marks_reviewed(self):
        import discord
        embed = discord.Embed(title='Staff Application | Pending', description='Review')
        embed.set_footer(text='Applicant ID: 123')
        post = SimpleNamespace(embeds=[embed], edit=AsyncMock())
        applicant = SimpleNamespace(send=AsyncMock())
        channel = SimpleNamespace(fetch_message=AsyncMock(return_value=post))
        interaction = SimpleNamespace(guild=object(), channel_id=career.REVIEW_CHANNEL, channel=channel, user=SimpleNamespace(roles=[SimpleNamespace(id=career.REVIEW_ROLE)], mention='<@42>'), message=SimpleNamespace(id=333), client=SimpleNamespace(fetch_user=AsyncMock(return_value=applicant)), response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        await career.decide(interaction, True)
        self.assertIn(career.STAFF_INVITE, applicant.send.await_args.kwargs['embed'].description)
        self.assertEqual(post.edit.await_args.kwargs['embed'].title, 'Staff Application | Accepted')

    async def test_public_review_channel_is_rejected(self):
        guild = SimpleNamespace(get_role=lambda _: object(), default_role=object())
        channel = SimpleNamespace(guild=guild, permissions_for=lambda _: SimpleNamespace(view_channel=True))
        client = SimpleNamespace(get_channel=lambda _: channel)
        with self.assertRaises(ValueError):
            await career.review_destination(client)

    async def test_long_answers_fit_in_embeds_without_losing_text(self):
        user = SimpleNamespace(id=1, mention='<@1>')
        answers = ['😀' * 2000 for _ in career.QUESTIONS]
        pages = career.application_embeds(user, answers)
        self.assertGreater(len(pages), 1)
        self.assertEqual(pages[-1].title, 'Staff Application | Pending')
        fields = [field for page in pages for field in page.fields]
        self.assertEqual(''.join(field.value for field in fields), ''.join(answers))
        for page in pages:
            self.assertLessEqual(len(page.fields), 25)
            total = career.text_units(page.title + page.description + page.footer.text)
            total += sum(career.text_units(field.name + field.value) for field in page.fields)
            self.assertLessEqual(total, 6000)
            self.assertTrue(all(career.text_units(field.value) <= 1024 for field in page.fields))


if __name__ == '__main__':
    unittest.main()

