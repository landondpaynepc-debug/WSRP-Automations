import asyncio
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord
import server_logs


class ServerLogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guild = SimpleNamespace(id=server_logs.GUILD_ID,
            me=SimpleNamespace(guild_permissions=SimpleNamespace(view_audit_log=True)))
        self.destination = SimpleNamespace(id=server_logs.LOG_CHANNEL_ID, guild=self.guild, send=AsyncMock())
        self.client = SimpleNamespace(user=SimpleNamespace(id=99), intents=SimpleNamespace(presences=True, message_content=True),
            wait_until_ready=AsyncMock(), get_guild=lambda _: self.guild,
            get_channel=lambda _: self.destination, fetch_channel=AsyncMock(return_value=self.destination))
        self.logger = server_logs.ServerLogger(self.client)

    def message(self, *, guild=None, channel_id=11, author_id=123, body="hello @everyone"):
        guild = guild or self.guild
        return SimpleNamespace(guild=guild, author=SimpleNamespace(id=author_id), content=body,
            channel=SimpleNamespace(id=channel_id), attachments=[], embeds=[],
            jump_url="https://discord.com/channels/1/2/3")

    async def test_sends_user_mentions_without_any_notifications(self):
        self.logger.start()
        self.logger.capture("message", self.message())
        self.logger.capture("raw_typing", SimpleNamespace(guild_id=self.guild.id, channel_id=11, user_id=123))
        await asyncio.wait_for(self.logger.queue.join(), timeout=2)
        await self.logger.stop()
        calls = self.destination.send.await_args_list
        self.assertTrue(calls)
        all_embeds = [embed for call in calls for embed in call.kwargs["embeds"]]
        self.assertTrue(any("<@123>" in (embed.description or "") for embed in all_embeds))
        for call in calls:
            self.assertEqual(call.kwargs["allowed_mentions"].to_dict()["parse"], [])

    async def test_logs_do_not_recurse_and_other_servers_are_ignored(self):
        self.logger.capture("message", self.message(channel_id=server_logs.LOG_CHANNEL_ID, author_id=99))
        self.logger.capture("message", self.message(guild=SimpleNamespace(id=999)))
        self.assertEqual(self.logger.queue.qsize(), 0)
        self.logger.capture("message", self.message(channel_id=server_logs.LOG_CHANNEL_ID, author_id=123))
        self.assertEqual(self.logger.queue.qsize(), 1)

    async def test_uncached_and_cached_deletes_and_edits(self):
        raw = SimpleNamespace(guild_id=self.guild.id, channel_id=11, message_id=33, cached_message=None)
        title, body = server_logs.render("raw_message_delete", (raw,), 99)
        self.assertEqual(title, "Message deleted")
        self.assertIn("Unknown user", body)
        cached = self.message(body="before")
        raw.cached_message = cached
        raw.data = {"content": "after"}
        title, body = server_logs.render("raw_message_edit", (raw,), 99)
        self.assertEqual(title, "Message edited")
        self.assertIn("<@123>", body)
        self.assertIn("before", body)
        self.assertIn("after", body)

    async def test_bulk_deletions_include_cached_user_messages(self):
        cached = self.message(body="deleted content")
        cached.id = 33
        raw = SimpleNamespace(guild_id=self.guild.id, channel_id=11, message_ids={33}, cached_messages=[cached])
        self.logger.capture("raw_bulk_message_delete", raw)
        self.assertEqual(self.logger.queue.qsize(), 2)
        self.logger.queue.get_nowait()
        detail = self.logger.queue.get_nowait()
        self.assertIn("<@123>", detail.description)
        self.assertIn("deleted content", detail.description)

    async def test_voice_member_roles_and_audit_actor_are_recorded(self):
        role_a, role_b = SimpleNamespace(id=1), SimpleNamespace(id=2)
        before = SimpleNamespace(id=123, guild=self.guild, roles=[role_a], nick="Old", timed_out_until=None,
                                 pending=False, guild_avatar=None)
        after = SimpleNamespace(id=123, guild=self.guild, roles=[role_b], nick="New", timed_out_until=None,
                                pending=False, guild_avatar=None)
        title, body = server_logs.render("member_update", (before, after), 99)
        self.assertEqual(title, "Member updated")
        self.assertIn("Role added", body)
        self.assertIn("Role removed", body)
        empty = SimpleNamespace(channel=None, mute=False, deaf=False, self_mute=False, self_deaf=False,
                                self_stream=False, self_video=False, suppress=False)
        joined = SimpleNamespace(**{**vars(empty), "channel": "Civilian 1"})
        title, body = server_logs.render("voice_state_update", (after, empty, joined), 99)
        self.assertEqual(title, "Voice state changed")
        self.assertIn("Civilian 1", body)
        audit = SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=234), target="target", reason="reason",
                                action=SimpleNamespace(name="ban"), before=[], after=[("name", "changed")])
        title, body = server_logs.render("audit_log_entry_create", (audit,), 99)
        self.assertIn("<@234>", body)
        self.assertIn("reason", body)

    async def test_stored_ephemeral_event_does_not_use_notifications(self):
        interaction = SimpleNamespace(guild_id=self.guild.id, channel_id=11, user=SimpleNamespace(id=123),
            type=discord.InteractionType.application_command, data={"name": "help", "options": []})
        _, body = server_logs.render("interaction", (interaction,), 99)
        self.assertIn("<@123>", body)
        self.assertIn("help", body)

    async def test_bot_dispatch_passes_events_to_logger(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        bot_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        dispatch = next(node for node in bot_class.body if isinstance(node, ast.FunctionDef) and node.name == "dispatch")
        wrapper = ast.ClassDef(name="TestBot", bases=[ast.Name(id="Parent", ctx=ast.Load())],
                               keywords=[], body=[dispatch], decorator_list=[])
        class Parent:
            def dispatch(self, event, *args, **kwargs):
                self.forwarded = (event, args, kwargs)
        namespace = {"Parent": Parent}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[wrapper], type_ignores=[])), "bot.py", "exec"), namespace)
        bot = namespace["TestBot"]()
        bot.server_logger = SimpleNamespace(capture=lambda *args: setattr(bot, "captured", args))
        bot.dispatch("message", 123)
        self.assertEqual(bot.forwarded, ("message", (123,), {}))
        self.assertEqual(bot.captured, ("message", 123))


if __name__ == "__main__":
    unittest.main()

