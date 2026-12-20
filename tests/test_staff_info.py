import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord
import staff_info


class StaffInfoTests(unittest.IsolatedAsyncioTestCase):
    async def test_panel_contains_banner_and_requested_information(self):
        panel = staff_info.panel()
        children = list(panel.walk_children())
        container = panel.children[0]
        self.assertIsInstance(container.children[0], discord.ui.MediaGallery)
        self.assertEqual(str(container.children[0].items[0].media.url), staff_info.BANNER)
        text = "\n".join(item.content for item in children if isinstance(item, discord.ui.TextDisplay))
        for expected in ("NRRYBJ", "$ssd", "$ssv", "$ssu", "$timeout", "$untimeout", "$kick", "$ban",
                         "$unban", "$purge", staff_info.SESSION_LINK):
            self.assertIn(expected, text)

    async def test_command_only_sends_in_staff_server(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        client = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        method = next(node for node in client.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_message")
        namespace = {"discord": discord, "GUILD": 1, "onboarding": SimpleNamespace(STAFF_GUILD=2),
                     "staff_info": staff_info, "NO_PINGS": discord.AllowedMentions.none(),
                     "AVORA_DEPARTMENT_GUILDS": {3}}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "bot.py", "exec"), namespace)
        for guild_id in (1, 2, 3, 4):
            with self.subTest(guild_id=guild_id):
                channel = SimpleNamespace(id=5, send=AsyncMock())
                message = SimpleNamespace(content="$staffinfo", author=SimpleNamespace(bot=False),
                                          guild=SimpleNamespace(id=guild_id), channel=channel,
                                          attachments=[], delete=AsyncMock())
                namespace.update({"PHOTO_CHANNEL": 99, "moderation": SimpleNamespace(COMMANDS=set()),
                                  "global_moderation": SimpleNamespace(GLOBAL_COMMANDS=set()), "SESSION_ART": {}})
                await namespace["on_message"](SimpleNamespace(), message)
                self.assertEqual(channel.send.await_count, int(guild_id == 2))
                self.assertEqual(message.delete.await_count, int(guild_id == 2))
                if guild_id == 2:
                    self.assertIsInstance(channel.send.await_args.kwargs["view"], discord.ui.LayoutView)


if __name__ == "__main__":
    unittest.main()

