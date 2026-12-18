import ast
import io
import logging
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord


class PhotoRepostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(pathlib.Path('bot.py').read_text(encoding='utf-8'))
        handler = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'repost_channel_photo')
        namespace = {'Path': pathlib.Path, 'discord': discord, 'logging': logging,
                     'log': logging.getLogger('photo-test'), 'NO_PINGS': discord.AllowedMentions.none()}
        exec(compile(ast.Module(body=[handler], type_ignores=[]), 'bot.py', 'exec'), namespace)
        self.repost = namespace['repost_channel_photo']
        self.events = []
        async def create_file(*, filename, use_cached, spoiler):
            return discord.File(io.BytesIO(b'image'), filename=filename, spoiler=spoiler)
        self.attachment = SimpleNamespace(filename='picture.png', content_type='image/png', description=None,
                                          is_spoiler=lambda: False, to_file=AsyncMock(side_effect=create_file))
        async def send(**kwargs):
            self.events.append('reposted')
        async def delete():
            self.events.append('deleted')
        channel = SimpleNamespace(id=2, permissions_for=lambda _: SimpleNamespace(send_messages=True, attach_files=True),
                                  send=AsyncMock(side_effect=send))
        self.message = SimpleNamespace(attachments=[self.attachment], guild=SimpleNamespace(me=object()), channel=channel,
                                       author=SimpleNamespace(mention='<@123>'), content='My photo', stickers=[],
                                       delete=AsyncMock(side_effect=delete))

    async def test_reposts_before_deleting_original(self):
        await self.repost(self.message)
        self.assertEqual(self.events, ['reposted', 'deleted'])
        self.message.delete.assert_awaited_once()

    async def test_does_not_delete_if_repost_fails(self):
        self.message.channel.send.side_effect = OSError('upload failed')
        await self.repost(self.message)
        self.message.delete.assert_not_awaited()

    async def test_does_not_delete_unsupported_mixed_attachments(self):
        self.message.attachments.append(SimpleNamespace(filename='notes.txt', content_type='text/plain'))
        await self.repost(self.message)
        self.message.channel.send.assert_not_awaited()
        self.message.delete.assert_not_awaited()

    async def test_spoiler_is_preserved(self):
        self.attachment.is_spoiler = lambda: True
        await self.repost(self.message)
        self.assertTrue(self.attachment.to_file.await_args.kwargs['spoiler'])
        view = self.message.channel.send.await_args.kwargs['view']
        gallery = next(item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery))
        self.assertTrue(gallery.items[0].spoiler)
        self.assertIn('SPOILER_', str(gallery.items[0].media.url))

    async def test_keeps_original_when_it_also_contains_a_sticker(self):
        self.message.stickers = [object()]
        await self.repost(self.message)
        self.message.channel.send.assert_awaited_once()
        self.message.delete.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

