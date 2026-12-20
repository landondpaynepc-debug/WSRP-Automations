import ast
import asyncio
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
import giveaways


class GiveawayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old_path = giveaways.STATE_PATH
        giveaways.STATE_PATH = Path.cwd() / ("giveaway-test-" + uuid.uuid4().hex + ".json")
        self.client = SimpleNamespace(add_view=lambda view: None, wait_until_ready=AsyncMock(),
                                      user=SimpleNamespace(id=99))
        self.manager = giveaways.GiveawayManager(self.client)

    async def asyncTearDown(self):
        await self.manager.stop()
        giveaways.STATE_PATH.unlink(missing_ok=True)
        giveaways.STATE_PATH = self.old_path

    def interaction(self, message, user=123):
        return SimpleNamespace(guild_id=1, channel_id=2, message=message, user=SimpleNamespace(id=user),
                               response=SimpleNamespace(defer=AsyncMock()),
                               followup=SimpleNamespace(send=AsyncMock()))

    async def test_command_validation(self):
        self.assertEqual(giveaways.parse_command("$giveaway 7d 1 10k Robux"), (604800, 1, "10k Robux"))
        for value in ("$giveaway", "$giveaway 0d 1 thing", "$giveaway 1d 0 thing",
                      "$giveaway 1d 21 thing", "$giveaway 1d x thing"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                giveaways.parse_command(value)

    async def test_entries_persist_deduplicate_and_survive_restart(self):
        post = SimpleNamespace(id=3, edit=AsyncMock())
        channel = SimpleNamespace(id=2, guild=SimpleNamespace(id=1), send=AsyncMock(return_value=post))
        await self.manager.create(channel, 4, 600, 1, "10k Robux")
        giveaway_id, item = next(iter(self.manager.items.items()))
        view = channel.send.await_args.kwargs["view"]
        mentions = channel.send.await_args.kwargs["allowed_mentions"].to_dict()
        self.assertEqual(mentions["roles"], [giveaways.GIVEAWAY_ROLE])
        self.assertEqual(mentions["parse"], [])
        container = view.children[0]
        self.assertIsInstance(container, discord.ui.Container)
        self.assertIsNone(container.accent_colour)
        self.assertIsInstance(container.children[0], discord.ui.MediaGallery)
        text = " ".join(child.content for child in view.walk_children()
                        if isinstance(child, discord.ui.TextDisplay))
        self.assertIn(f"<@&{giveaways.GIVEAWAY_ROLE}>", text)
        buttons = [child for child in view.walk_children() if isinstance(child, discord.ui.Button)]
        self.assertEqual([(button.label, button.disabled) for button in buttons],
                         [("Enter", False), ("0 Entries", True)])
        first = self.interaction(post)
        await self.manager.enter(first, giveaway_id)
        updated = post.edit.await_args.kwargs["view"]
        buttons = [child for child in updated.walk_children() if isinstance(child, discord.ui.Button)]
        self.assertEqual(buttons[1].label, "1 Entry")
        duplicate = self.interaction(post)
        await self.manager.enter(duplicate, giveaway_id)
        self.assertEqual(item["entries"], [123])
        self.assertIn("already entered", duplicate.followup.send.await_args.args[0])
        restored = giveaways.GiveawayManager(self.client)
        restored.start()
        try:
            self.assertEqual(restored.items[giveaway_id]["entries"], [123])
            self.assertEqual(restored.items[giveaway_id]["message_id"], 3)
        finally:
            await restored.stop()

    async def test_expiration_selects_distinct_winners_and_disables_button(self):
        post = SimpleNamespace(id=3, edit=AsyncMock())
        channel = SimpleNamespace(id=2, guild=SimpleNamespace(id=1), send=AsyncMock(return_value=post),
                                  fetch_message=AsyncMock(return_value=post))
        self.client.get_channel = lambda channel_id: channel
        await self.manager.create(channel, 4, 600, 5, "10k Robux")
        giveaway_id, item = next(iter(self.manager.items.items()))
        await self.manager.enter(self.interaction(post, 123), giveaway_id)
        await self.manager.enter(self.interaction(post, 456), giveaway_id)
        item["ends_at"] = time.time() - 1
        await self.manager.expire(giveaway_id)
        self.assertEqual(set(item["winners"]), {123, 456})
        self.assertTrue(item["display_closed"])
        kwargs = post.edit.await_args.kwargs
        buttons = [child for child in kwargs["view"].walk_children() if isinstance(child, discord.ui.Button)]
        self.assertTrue(all(button.disabled for button in buttons))
        text = " ".join(child.content for child in kwargs["view"].walk_children()
                        if isinstance(child, discord.ui.TextDisplay))
        self.assertIn("<@123>", text)

    async def test_no_entries_and_late_entries(self):
        post = SimpleNamespace(id=3, edit=AsyncMock())
        channel = SimpleNamespace(id=2, guild=SimpleNamespace(id=1), send=AsyncMock(return_value=post),
                                  fetch_message=AsyncMock(return_value=post))
        self.client.get_channel = lambda channel_id: channel
        await self.manager.create(channel, 4, 600, 1, "Prize")
        giveaway_id, item = next(iter(self.manager.items.items()))
        item["ends_at"] = time.time() - 1
        late = self.interaction(post)
        await self.manager.enter(late, giveaway_id)
        self.assertIn("ended", late.followup.send.await_args.args[0])
        await self.manager.expire(giveaway_id)
        self.assertEqual(item["winners"], [])
        text = " ".join(child.content for child in post.edit.await_args.kwargs["view"].walk_children()
                        if isinstance(child, discord.ui.TextDisplay))
        self.assertIn("No valid entries", text)

    async def test_refresh_converts_legacy_and_preserves_current_panels(self):
        post = SimpleNamespace(id=3, edit=AsyncMock(), flags=SimpleNamespace(components_v2=False))
        channel = SimpleNamespace(id=2, guild=SimpleNamespace(id=1), send=AsyncMock(return_value=post),
                                  fetch_message=AsyncMock(return_value=post))
        self.client.get_channel = lambda channel_id: channel
        await self.manager.create(channel, 4, 600, 1, "Prize")
        giveaway_id, item = next(iter(self.manager.items.items()))
        await self.manager.refresh(giveaway_id)
        legacy = post.edit.await_args.kwargs
        self.assertIsNone(legacy["embed"])
        self.assertIsNone(legacy["content"])
        self.assertIsInstance(legacy["view"], discord.ui.LayoutView)
        post.flags.components_v2 = True
        await self.manager.refresh(giveaway_id)
        current = post.edit.await_args.kwargs
        self.assertNotIn("embed", current)
        self.assertNotIn("content", current)
        self.assertTrue(current["view"].is_persistent())

    async def test_routing_and_staff_restriction(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        bot_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        methods = [node for node in bot_class.body if isinstance(node, ast.AsyncFunctionDef)
                   and node.name in ("on_message", "process_command")]
        namespace = {"discord": discord, "GUILD": 1, "PHOTO_CHANNEL": 99,
                     "AVORA_DEPARTMENT_GUILDS": {10}, "onboarding": SimpleNamespace(STAFF_GUILD=2),
                     "moderation": SimpleNamespace(COMMANDS={}),
                     "global_moderation": SimpleNamespace(GLOBAL_COMMANDS={}), "SESSION_ART": {},
                     "TEAMS": {"general": ("general", 3, "")},
                     "STAFF_COMMAND_ROLES": {3},
                     "is_staff": lambda author, roles: author.staff, "giveaways": giveaways,
                     "NO_PINGS": discord.AllowedMentions.none()}
        exec(compile(ast.Module(body=methods, type_ignores=[]), "bot.py", "exec"), namespace)
        for guild_id, staff, expected in ((1, True, True), (1, False, False), (10, True, False)):
            with self.subTest(guild_id=guild_id, staff=staff):
                channel = SimpleNamespace(id=5, send=AsyncMock())
                message = SimpleNamespace(content="$giveaway 7d 1 10k Robux",
                    author=SimpleNamespace(id=4, bot=False, staff=staff), channel=channel,
                    guild=SimpleNamespace(id=guild_id), attachments=[], delete=AsyncMock())
                manager = SimpleNamespace(create=AsyncMock())
                bot = SimpleNamespace(giveaway_manager=manager)
                bot.process_command = lambda msg: namespace["process_command"](bot, msg)
                await namespace["on_message"](bot, message)
                self.assertEqual(manager.create.await_count, int(expected))


if __name__ == "__main__":
    unittest.main()

