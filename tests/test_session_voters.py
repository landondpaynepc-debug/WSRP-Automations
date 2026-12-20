import ast
import asyncio
import base64
import hashlib
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
import uuid

import discord
from discord.components import _component_factory
import session_votes


class SessionVoterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.old_path = session_votes.STATE_PATH
        session_votes.STATE_PATH = Path.cwd() / f"session-voters-test-{uuid.uuid4().hex}.json"
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        wanted = {"vote_token", "CastSessionVote", "announcement_view", "change_session"}
        nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and node.name in wanted]
        self.ns = {"discord": discord, "asyncio": asyncio, "base64": base64, "hashlib": hashlib,
                   "session_votes": session_votes, "log": logging.getLogger("session-voters-test"),
                   "vote_lock": asyncio.Lock(), "VOTE_STATE": "votes:", "VOTE_GOAL": 13,
                   "SESSION_ART": {name: "https://example.com/banner.png" for name in ("$ssu", "$ssv", "$ssd")},
                   "VOTE_PING_ROLES": (50,), "NO_PINGS": discord.AllowedMentions.none()}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), self.ns)

    async def asyncTearDown(self):
        session_votes.STATE_PATH.unlink(missing_ok=True)
        session_votes.STATE_PATH = self.old_path

    async def test_vote_records_member_for_later_announcement(self):
        view = self.ns["announcement_view"]("$ssv")
        post = SimpleNamespace(id=123, components=[_component_factory(item) for item in view.to_components()])
        channel = SimpleNamespace(fetch_message=AsyncMock(return_value=post))
        interaction = SimpleNamespace(user=SimpleNamespace(id=456), channel=channel, message=post,
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        self.ns["deliver_panel"] = AsyncMock()
        await self.ns["CastSessionVote"]().callback(interaction)
        self.assertEqual(session_votes.voters(post.id), [456])
        self.assertIn("vote is in", interaction.followup.send.await_args.args[0])

    async def test_failed_vote_edit_does_not_save_entry(self):
        view = self.ns["announcement_view"]("$ssv")
        post = SimpleNamespace(id=123, components=[_component_factory(item) for item in view.to_components()])
        interaction = SimpleNamespace(user=SimpleNamespace(id=456),
            channel=SimpleNamespace(fetch_message=AsyncMock(return_value=post)), message=post,
            response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()))
        self.ns["deliver_panel"] = AsyncMock(side_effect=ValueError("could not edit"))
        await self.ns["CastSessionVote"]().callback(interaction)
        self.assertEqual(session_votes.voters(post.id), [])
        self.assertIn("couldn't update", interaction.followup.send.await_args.args[0])

    async def test_start_mentions_saved_voters_without_needing_member_cache(self):
        session_votes.add(123, 456)
        session_votes.add(123, 789)
        tokens = [self.ns["vote_token"](123, user_id) for user_id in (456, 789)]
        poll = SimpleNamespace(id=123)
        channel = type("Channel", (), {})()
        channel.id, channel.last_message_id, channel.send = 12, 200, AsyncMock()
        guild = SimpleNamespace(get_channel=lambda _: channel, text_channels=[], chunked=False, chunk=AsyncMock())
        message = SimpleNamespace(id=300, guild=guild, channel=channel)
        self.ns.update({"SESSION_CHANNEL": 12, "last_vote_channel": None,
                        "latest_event": AsyncMock(side_effect=[(None, None, []), (poll, "$ssv", tokens)]),
                        "deliver_panel": AsyncMock(),
                        "voice_session_lock": SimpleNamespace(unlock_channels=AsyncMock(return_value=(0, 0)))})
        await self.ns["change_session"](message, "$ssu")
        guild.chunk.assert_not_awaited()
        announcement = self.ns["deliver_panel"].await_args_list[0].kwargs
        items = list(announcement["view"].walk_children())
        text = " ".join(item.content for item in items if isinstance(item, discord.ui.TextDisplay))
        self.assertIn("<@456>", text)
        self.assertIn("<@789>", text)
        self.assertEqual(set(announcement["allowed_mentions"].to_dict()["users"]), {456, 789})
        self.assertEqual(session_votes.voters(123), [])


if __name__ == "__main__":
    unittest.main()

