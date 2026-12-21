import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord
import session_boost


class SessionBoostTests(unittest.IsolatedAsyncioTestCase):
    async def test_panel_has_banner_roles_and_join_button(self):
        roles = [SimpleNamespace(id=123, mention="<@&123>")]
        view = session_boost.panel("Code-123", 456, roles)
        items = list(view.walk_children())
        gallery = next(item for item in items if isinstance(item, discord.ui.MediaGallery))
        self.assertEqual(str(gallery.items[0].media.url), session_boost.BANNER)
        text = " ".join(item.content for item in items if isinstance(item, discord.ui.TextDisplay))
        self.assertIn("Low Player Count", text)
        self.assertIn("<@&123>", text)
        self.assertIn("<@456>", text)
        button = next(item for item in items if isinstance(item, discord.ui.Button))
        self.assertEqual(button.url, "https://policeroleplay.community/join/Code-123")

    async def test_quick_join_is_disabled_when_code_is_unavailable(self):
        view = session_boost.panel(None, 456, [])
        items = list(view.walk_children())
        button = next(item for item in items if isinstance(item, discord.ui.Button))
        self.assertTrue(button.disabled)
        self.assertTrue(any("unavailable" in item.content.lower() for item in items
                            if isinstance(item, discord.ui.TextDisplay)))

    async def test_staff_command_posts_to_sessions_and_deletes_command(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        methods = [node for node in cls.body if isinstance(node, ast.AsyncFunctionDef)
                   and node.name in ("on_message", "process_command")]
        staff_role = SimpleNamespace(id=session_boost.STAFF_ROLE_ID, mention="<@&1579408438579044412>", name="Staff")
        notifications = SimpleNamespace(id=777, mention="<@&777>", name="Session Notifications")
        target = SimpleNamespace(id=12, send=AsyncMock())
        guild = SimpleNamespace(id=1, roles=[staff_role, notifications],
                                get_role=lambda role_id: staff_role if role_id == staff_role.id else None,
                                get_channel=lambda _: target)
        ns = {"discord": discord, "GUILD": 1, "SESSION_CHANNEL": 12,
              "AVORA_DEPARTMENT_GUILDS": set(), "PHOTO_CHANNEL": 99,
              "onboarding": SimpleNamespace(STAFF_GUILD=2), "moderation": SimpleNamespace(COMMANDS=set()),
              "global_moderation": SimpleNamespace(GLOBAL_COMMANDS=set()), "SESSION_ART": {},
              "STAFF_COMMAND_ROLES": {3}, "is_staff": lambda author, roles: author.staff,
              "NO_PINGS": discord.AllowedMentions.none(), "session_boost": session_boost,
              "server_snapshot": AsyncMock(return_value={"JoinKey": "ABC"})}
        exec(compile(ast.Module(body=methods, type_ignores=[]), "bot.py", "exec"), ns)
        command_channel = SimpleNamespace(id=13, send=AsyncMock())
        message = SimpleNamespace(content="$boost", author=SimpleNamespace(id=456, bot=False, staff=True),
                                  guild=guild, channel=command_channel, attachments=[], id=222, delete=AsyncMock())
        bot = SimpleNamespace()
        bot.process_command = lambda msg: ns["process_command"](bot, msg)
        await ns["on_message"](bot, message)
        target.send.assert_awaited_once()
        message.delete.assert_awaited_once()
        kwargs = target.send.await_args.kwargs
        self.assertEqual(set(kwargs["allowed_mentions"].to_dict()["roles"]), {staff_role.id, notifications.id})
        self.assertEqual(kwargs["allowed_mentions"].to_dict()["parse"], [])
        button = next(item for item in kwargs["view"].walk_children() if isinstance(item, discord.ui.Button))
        self.assertEqual(button.url, "https://policeroleplay.community/join/ABC")
        message.author.staff = False
        target.send.reset_mock()
        await ns["process_command"](bot, message)
        target.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

