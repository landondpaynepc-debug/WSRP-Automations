import asyncio
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import uuid

import voice_overflow
import voice_session_lock


class FakeVoice:
    def __init__(self, channel_id, name, guild, category):
        self.id, self.name, self.guild, self.category = channel_id, name, guild, category
        self.category_id = category.id
        self.members = []
        self.move = AsyncMock()
        self.delete = AsyncMock()
        self.clone = AsyncMock(side_effect=self.make_clone)

    async def make_clone(self, *, name, reason):
        channel = FakeVoice(self.guild.next_id, name, self.guild, self.category)
        self.guild.next_id += 1
        self.guild.channels_by_id[channel.id] = channel
        return channel


class VoiceOverflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        suffix = uuid.uuid4().hex
        self.old_overflow = voice_overflow.STATE_PATH
        self.old_lock = voice_session_lock.STATE_PATH
        voice_overflow.STATE_PATH = Path.cwd() / f"overflow-test-{suffix}.json"
        voice_session_lock.STATE_PATH = Path.cwd() / f"lock-test-{suffix}.json"
        self.patcher = patch.object(voice_overflow.discord, "VoiceChannel", FakeVoice)
        self.patcher.start()
        self.guild = SimpleNamespace(voice_channels=[], channels_by_id={}, next_id=900)
        self.guild.get_channel = lambda channel_id: self.guild.channels_by_id.get(channel_id)
        category = SimpleNamespace(id=5)
        self.base = FakeVoice(1582201443128053852, "Traffic stop 1", self.guild, category)
        self.base.members = [object()]
        self.guild.voice_channels.append(self.base)
        self.guild.channels_by_id[self.base.id] = self.base
        self.manager = voice_overflow.OverflowManager()
        self.manager.start()

    async def asyncTearDown(self):
        self.patcher.stop()
        voice_overflow.STATE_PATH.unlink(missing_ok=True)
        voice_session_lock.STATE_PATH.unlink(missing_ok=True)
        voice_overflow.STATE_PATH = self.old_overflow
        voice_session_lock.STATE_PATH = self.old_lock

    async def test_creates_numbered_channels_below_group_and_caps_at_four(self):
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        second.members = [object()]
        await self.manager.handle(self.guild, None, second)
        third = self.manager.created[901]
        third.members = [object()]
        await self.manager.handle(self.guild, None, third)
        await self.manager.handle(self.guild, None, third)
        self.assertEqual(self.base.clone.await_count, 3)
        self.assertEqual([call.kwargs["name"] for call in self.base.clone.await_args_list],
                         ["Traffic stop 2", "Traffic stop 3", "Traffic stop 4"])
        channels = list(self.manager.created.values())
        channels[0].move.assert_awaited_once()
        self.assertEqual(channels[0].move.await_args.kwargs["after"], self.base)
        self.assertEqual(channels[1].move.await_args.kwargs["after"], channels[0])

    async def test_simultaneous_joins_do_not_duplicate_channel_numbers(self):
        await asyncio.gather(*(self.manager.handle(self.guild, None, self.base) for _ in range(6)))
        self.assertEqual([call.kwargs["name"] for call in self.base.clone.await_args_list],
                         ["Traffic stop 2"])

    async def test_fourth_only_exists_when_third_is_occupied(self):
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        second.members = [object()]
        await self.manager.handle(self.guild, None, second)
        third = self.manager.created[901]
        await self.manager.handle(self.guild, None, self.base)
        self.assertEqual(self.base.clone.await_count, 2)
        third.members = [object()]
        await self.manager.handle(self.guild, None, third)
        fourth = self.manager.created[902]
        self.assertEqual(fourth.name, "Traffic stop 4")
        third.members = []
        await self.manager.handle(self.guild, third, None)
        fourth.delete.assert_awaited_once()

    async def test_restart_cleans_old_unneeded_channels(self):
        extras = []
        for channel_id, number in ((900, 2), (901, 3), (902, 4)):
            channel = FakeVoice(channel_id, f"Traffic stop {number}", self.guild, self.base.category)
            self.guild.voice_channels.append(channel)
            self.guild.channels_by_id[channel.id] = channel
            self.manager.channels[str(channel.id)] = {"base": self.base.id, "used": False}
            extras.append(channel)
        self.manager.save()
        restored = voice_overflow.OverflowManager()
        restored.start()
        await restored.reconcile(self.guild)
        extras[0].delete.assert_not_awaited()
        extras[1].delete.assert_awaited_once()
        extras[2].delete.assert_awaited_once()

    async def test_all_four_original_channels_are_configured(self):
        self.assertEqual(set(voice_overflow.BASES),
                         {1584119845182640308, 1582201596480192614, 1582201823190851734, 1582201443128053852})

    async def test_occupied_copy_spawns_next_and_is_deleted_when_empty(self):
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        second.members = [object()]
        await self.manager.handle(self.guild, self.base, second)
        self.assertEqual(self.base.clone.await_count, 2)
        self.assertTrue(self.manager.channels[str(second.id)]["used"])
        second.members = []
        await self.manager.handle(self.guild, second, None)
        second.delete.assert_awaited_once()
        self.assertNotIn(str(second.id), self.manager.channels)
        self.base.delete.assert_not_awaited()

    async def test_unused_copy_is_deleted_when_original_becomes_empty(self):
        self.base.members = [object()]
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        self.assertFalse(self.manager.channels[str(second.id)]["used"])
        self.base.members = []
        await self.manager.handle(self.guild, self.base, None)
        second.delete.assert_awaited_once()
        self.assertNotIn(str(second.id), self.manager.channels)
        self.base.delete.assert_not_awaited()

    async def test_unused_copy_is_kept_while_group_is_occupied(self):
        self.base.members = [object()]
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        await self.manager.handle(self.guild, self.base, None)
        second.delete.assert_not_awaited()

    async def test_restart_removes_unused_copy_when_original_is_empty(self):
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        self.base.members = []
        restored = voice_overflow.OverflowManager()
        restored.start()
        await restored.reconcile(self.guild)
        second.delete.assert_awaited_once()

    async def test_restart_removes_previously_used_empty_copies(self):
        await self.manager.handle(self.guild, None, self.base)
        second = self.manager.created[900]
        second.members = [object()]
        await self.manager.handle(self.guild, self.base, second)
        second.members = []
        restored = voice_overflow.OverflowManager()
        restored.start()
        await restored.reconcile(self.guild)
        second.delete.assert_awaited_once()
        self.assertNotIn(str(second.id), restored.channels)

    async def test_locked_base_copies_unlock_recovery_state(self):
        original = {"0:123": None, "0:456": True}
        voice_session_lock.save_state({str(self.base.id): original})
        await self.manager.handle(self.guild, None, self.base)
        self.assertEqual(voice_session_lock.load_state()["900"], original)

    async def test_manual_channels_are_counted_but_not_deleted(self):
        manual = FakeVoice(800, "Traffic stop 2", self.guild, self.base.category)
        manual.members = [object()]
        self.guild.voice_channels.append(manual)
        self.guild.channels_by_id[manual.id] = manual
        await self.manager.handle(self.guild, None, self.base)
        self.assertEqual(self.base.clone.await_args.kwargs["name"], "Traffic stop 3")
        await self.manager.handle(self.guild, manual, None)
        manual.delete.assert_not_awaited()

    async def test_bot_passes_voice_events_to_overflow_manager(self):
        tree = ast.parse(Path("bot.py").read_text(encoding="utf-8"))
        client = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "WSRP")
        method = next(node for node in client.body if isinstance(node, ast.AsyncFunctionDef)
                      and node.name == "on_voice_state_update")
        namespace = {"GUILD": 1, "FACULTY_TEAM_CHANNEL": 99, "discord": voice_overflow.discord}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "bot.py", "exec"), namespace)
        manager = SimpleNamespace(handle=AsyncMock())
        bot = SimpleNamespace(voice_overflow=manager)
        guild = SimpleNamespace(id=1)
        member = SimpleNamespace(guild=guild, bot=False)
        before, after = SimpleNamespace(channel=None), SimpleNamespace(channel=self.base)
        await namespace["on_voice_state_update"](bot, member, before, after)
        manager.handle.assert_awaited_once_with(guild, None, self.base)


if __name__ == "__main__":
    unittest.main()

