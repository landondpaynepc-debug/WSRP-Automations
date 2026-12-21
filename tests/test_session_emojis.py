import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock
from urllib.parse import quote

import discord
from discord.components import _component_factory


class VoteButton(discord.ui.Button):
    def __init__(self, closed=False):
        super().__init__(label="Vote", custom_id="vote", disabled=closed)


class SessionEmojiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        wanted = {"SessionRefresh", "SessionAlerts", "session_view", "announcement_view"}
        nodes = [node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))
                 and node.name in wanted]
        self.ns = {"discord": discord, "quote": quote, "SESSION_REFRESH": "refresh",
                   "SESSION_ALERTS": "alerts", "CastSessionVote": VoteButton, "VOTE_GOAL": 13,
                   "VOTE_STATE": "votes:", "VOTE_PING_ROLES": (50,),
                   "SESSION_ART": {key: "https://example.com/banner.png" for key in ("$ssv", "$ssu", "$ssd")}}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), self.ns)

    async def test_session_info_uses_requested_emojis_and_values(self):
        panel = self.ns["session_view"]({"CurrentPlayers": 3, "Queue": [1, 2],
                                        "Players": [{"Permission": "Server Moderator"}]})
        texts = [item.content for item in panel.walk_children() if isinstance(item, discord.ui.TextDisplay)]
        self.assertTrue(any("<:pastelwhitegamecontroller:1584361529447551186> In-Game Information" in s for s in texts))
        self.assertIn("**<:membericon:1584361484811640843> Player Count**", texts)
        self.assertIn("**<:whitelinkchainicon:1584361407745630208> In Queue**", texts)
        self.assertIn("**<:whiteclipboardicon:1584361432802398228> Staff In-Game**", texts)
        buttons = [item.label for item in panel.walk_children() if isinstance(item, discord.ui.Button)]
        self.assertIn("3", buttons)
        self.assertIn("2", buttons)
        self.assertIn("1", buttons)

    async def test_session_vote_uses_new_controller_emoji(self):
        panel = self.ns["announcement_view"]("$ssv")
        text = " ".join(item.content for item in panel.walk_children() if isinstance(item, discord.ui.TextDisplay))
        self.assertIn("<:pastelwhitegamecontroller:1584361529447551186> Session Vote", text)
        self.assertNotIn("🎮", text)

    async def test_existing_vote_refresh_keeps_voter_state(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        client_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        method = next(node for node in client_class.body
                      if isinstance(node, ast.AsyncFunctionDef) and node.name == "update_sessions")
        old = self.ns["announcement_view"]("$ssv", ["AbCdEfG"])
        for item in old.walk_children():
            if isinstance(item, discord.ui.TextDisplay):
                item.content = item.content.replace("<:pastelwhitegamecontroller:1584361529447551186>", "🎮")
        post = SimpleNamespace(author=SimpleNamespace(id=7),
            components=[_component_factory(item) for item in old.to_components()],
            attachments=[SimpleNamespace(filename="wsrp-example.com.png")])
        async def history(**kwargs):
            yield post
        hub = SimpleNamespace(id=1, name="sessions", history=history)
        guild = SimpleNamespace(get_channel=lambda _: hub, text_channels=[hub])
        self.ns.update({"GUILD": 5, "SESSION_CHANNEL": 1, "session_event": lambda _: ("$ssv", ["AbCdEfG"]),
                        "NO_PINGS": discord.AllowedMentions.none(), "deliver_panel": AsyncMock(),
                        "sync_session": AsyncMock()})
        exec(compile(ast.Module(body=[method], type_ignores=[]), "bot.py", "exec"), self.ns)
        bot = SimpleNamespace(wait_until_ready=AsyncMock(), get_guild=lambda _: guild,
                              user=SimpleNamespace(id=7), is_closed=lambda: True)
        await self.ns["update_sessions"](bot)
        view = self.ns["deliver_panel"].await_args.kwargs["view"]
        children = list(view.walk_children())
        text = " ".join(item.content for item in children if isinstance(item, discord.ui.TextDisplay))
        self.assertIn("<:pastelwhitegamecontroller:1584361529447551186>", text)
        self.assertTrue(any(getattr(item, "custom_id", None) == "votes:AbCdEfG" for item in children))


if __name__ == "__main__":
    unittest.main()

