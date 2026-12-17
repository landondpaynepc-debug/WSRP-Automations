import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from bot import repost_channel_photo


class Attachment:
    def __init__(self, filename="pic.png", content_type="image/png", spoiler=False):
        self.filename = filename
        self.content_type = content_type
        self.description = None
        self._spoiler = spoiler

    async def to_file(self, *, filename, use_cached, spoiler):
        return discord.File(io.BytesIO(b"test image"), filename=filename)

    def is_spoiler(self):
        return self._spoiler


def photo_message(attachments=None, *, allowed=True):
    permissions = SimpleNamespace(send_messages=allowed, attach_files=allowed, manage_messages=allowed)
    channel = SimpleNamespace(id=1579409334410940478,
                              permissions_for=Mock(return_value=permissions),
                              send=AsyncMock())
    return SimpleNamespace(attachments=attachments if attachments is not None else [Attachment()],
                           guild=SimpleNamespace(me=object()),
                           channel=channel, author=SimpleNamespace(mention="<@123>"),
                           content="Example caption", delete=AsyncMock())


class PhotoTests(unittest.IsolatedAsyncioTestCase):
    async def test_reposts_and_preserves_original(self):
        message = photo_message([Attachment(), Attachment("other.jpg", "image/jpeg", True)])
        await repost_channel_photo(message)
        message.channel.send.assert_awaited_once()
        message.delete.assert_not_awaited()
        kwargs = message.channel.send.await_args.kwargs
        components = str(kwargs["view"].to_components())
        self.assertIn("<@123>", components)
        self.assertIn("Example caption", components)
        self.assertIn("attachment://photo-1.png", components)
        self.assertIn("attachment://photo-2.jpg", components)
        self.assertIn("'spoiler': True", components)

    async def test_send_failure_keeps_original(self):
        message = photo_message()
        message.channel.send.side_effect = OSError("upload failed")
        with self.assertLogs("wsrp", level="ERROR"):
            await repost_channel_photo(message)
        message.delete.assert_not_awaited()

    async def test_mixed_attachments_are_not_deleted(self):
        message = photo_message([Attachment(), Attachment("document.pdf", "application/pdf")])
        await repost_channel_photo(message)
        message.channel.send.assert_not_awaited()
        message.delete.assert_not_awaited()

    async def test_missing_permission_does_not_repost(self):
        message = photo_message(allowed=False)
        await repost_channel_photo(message)
        message.channel.send.assert_not_awaited()
        message.delete.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
