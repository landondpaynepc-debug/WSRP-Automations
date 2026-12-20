import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord


class Role:
    def __init__(self, role_id):
        self.id = role_id


class TicketTeamsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        names = {"TEAMS", "LEGACY_TICKET_ROLES", "STAFF_COMMAND_ROLES", "ICONS", "LEVELS"}
        definitions = {"SupportButton", "Assistance", "ticket_state", "destination_team", "migrate_ticket_access",
                       "manage_ticket"}
        nodes = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
                nodes.append(node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in definitions:
                nodes.append(node)
        self.ns = {"discord": discord, "GUILD": 1, "BUTTON_PREFIX": "wsrp:assistance:open:v2:",
                   "BANNER": "https://example.com/banner.png"}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "bot.py", "exec"), self.ns)

    async def test_panel_has_general_and_high_rank_and_board_is_escalation_only(self):
        panel = self.ns["Assistance"]()
        buttons = [item for item in panel.walk_children() if isinstance(item, discord.ui.Button)]
        self.assertEqual([item.team for item in buttons], ["general", "management"])
        labels = " ".join(item.content for item in panel.walk_children() if isinstance(item, discord.ui.TextDisplay))
        self.assertIn("General Support", labels)
        self.assertIn("High Rank Support", labels)
        self.assertNotIn("Ownership", labels)
        teams = self.ns["TEAMS"]
        self.assertEqual(teams["general"][1], 1579408438579044412)
        self.assertEqual(teams["management"][:2], ("High Rank Support", 1584120834304385065))
        self.assertEqual(teams["ownership"][:2], ("Board of Directors", 1584120232845254666))
        destination = self.ns["destination_team"]
        self.assertEqual(destination("general", 1), "management")
        self.assertEqual(destination("management", 1), "ownership")
        self.assertIsNone(destination("ownership", 1))
        self.assertEqual(destination("ownership", -1), "management")

    async def test_existing_tickets_move_access_to_the_right_team(self):
        for key in ("management", "ownership"):
            with self.subTest(key=key):
                old = Role(1579407244787982388 if key == "management" else 1579407241818415246)
                target = Role(self.ns["TEAMS"][key][1])
                other = Role(9999)
                overwrites = {old: discord.PermissionOverwrite(view_channel=True),
                              other: discord.PermissionOverwrite(view_channel=True)}
                guild = SimpleNamespace(get_role=lambda role_id: target if role_id == target.id else None)
                channel = SimpleNamespace(topic=f"wsrp-ticket/123/{key}", overwrites=overwrites, guild=guild,
                                          edit=AsyncMock())
                self.assertTrue(await self.ns["migrate_ticket_access"](channel))
                changed = channel.edit.await_args.kwargs["overwrites"]
                self.assertNotIn(old, changed)
                self.assertIn(other, changed)
                self.assertTrue(changed[target].view_channel)
                self.assertTrue(changed[target].send_messages)
                channel.edit.reset_mock()
                self.assertFalse(await self.ns["migrate_ticket_access"](channel))
                channel.edit.assert_not_awaited()

    async def test_missing_new_role_does_not_remove_existing_access(self):
        old = Role(1579407244787982388)
        channel = SimpleNamespace(topic="wsrp-ticket/123/management",
            overwrites={old: discord.PermissionOverwrite(view_channel=True)},
            guild=SimpleNamespace(get_role=lambda _: None), edit=AsyncMock())
        with self.assertRaises(ValueError):
            await self.ns["migrate_ticket_access"](channel)
        self.assertIn(old, channel.overwrites)
        channel.edit.assert_not_awaited()

    async def test_existing_non_ticket_staff_command_access_is_preserved(self):
        self.assertEqual(self.ns["STAFF_COMMAND_ROLES"],
                         {1579408438579044412, 1579407244787982388, 1579407241818415246})

    async def test_escalation_replaces_assigned_role(self):
        self.ns.update({"mutating_tickets": set(), "closing": set(),
                        "is_staff": lambda user, role_ids: bool(user.roles & role_ids),
                        "read_card": lambda _: ("profile", "reason", None, self.header, True),
                        "save_card": AsyncMock()})
        for source, destination in (("general", "management"), ("management", "ownership")):
            with self.subTest(source=source):
                previous = Role(self.ns["TEAMS"][source][1])
                target = Role(self.ns["TEAMS"][destination][1])
                target.mention = f"<@&{target.id}>"
                legacy = Role(1579407244787982388)
                channel = SimpleNamespace(id=50, topic=f"wsrp-ticket/123/{source}",
                    overwrites={previous: discord.PermissionOverwrite(view_channel=True),
                                legacy: discord.PermissionOverwrite(view_channel=True)},
                    fetch_message=AsyncMock(return_value=object()), edit=AsyncMock(), send=AsyncMock())
                guild = SimpleNamespace(fetch_channel=AsyncMock(return_value=channel),
                                        get_role=lambda role_id: target if role_id == target.id else None)
                channel.guild = guild
                user = SimpleNamespace(id=5, mention="<@5>", roles={previous.id})
                interaction = SimpleNamespace(channel_id=50, guild_id=1, guild=guild, user=user,
                    message=SimpleNamespace(id=12), response=SimpleNamespace(defer=AsyncMock()),
                    followup=SimpleNamespace(send=AsyncMock()))
                self.header = "## " + self.ns["TEAMS"][source][0]
                await self.ns["manage_ticket"](interaction, "up")
                edit = channel.edit.await_args.kwargs
                self.assertEqual(edit["topic"], f"wsrp-ticket/123/{destination}")
                self.assertIn(target, edit["overwrites"])
                self.assertNotIn(previous, edit["overwrites"])
                self.assertNotIn(legacy, edit["overwrites"])
                self.assertIn(self.ns["TEAMS"][destination][0], interaction.followup.send.await_args.args[0])


if __name__ == "__main__":
    unittest.main()

