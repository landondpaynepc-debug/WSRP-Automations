import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bot import GUILD, WSRP


def event(content, *, author_bot=False):
    return SimpleNamespace(
        content=content, author=SimpleNamespace(bot=author_bot),
        guild=SimpleNamespace(id=GUILD),
        channel=SimpleNamespace(id=999), attachments=[], delete=AsyncMock(),
    )


class CommandDeletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_global_and_verification_commands_are_removed(self):
        client = SimpleNamespace(process_command=AsyncMock())
        for content in ("$globalban 123456789012345 reason", "$unglobalban 123456789012345 reason",
                        "$verify lock", "$ssu", "$cmds", "$department"):
            message = event(content)
            await WSRP.on_message(client, message)
            message.delete.assert_awaited_once()

    async def test_delete_even_when_command_fails(self):
        client = SimpleNamespace(process_command=AsyncMock(side_effect=RuntimeError("test failure")))
        message = event("$globalban 123456789012345 reason")
        with self.assertRaises(RuntimeError):
            await WSRP.on_message(client, message)
        message.delete.assert_awaited_once()

    async def test_unknown_or_bot_messages_are_untouched(self):
        client = SimpleNamespace(process_command=AsyncMock())
        for message in (event("hello"), event("$unknown example"), event("$cmds", author_bot=True)):
            await WSRP.on_message(client, message)
            message.delete.assert_not_awaited()
        client.process_command.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
