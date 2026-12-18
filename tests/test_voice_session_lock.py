import uuid
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
import voice_session_lock as locks


class Voice:
    def __init__(self, channel_id, guild_id):
        self.id = channel_id
        self.category_id = locks.CATEGORY_ID
        self.guild_id = guild_id
        self.permissions = {}
        self.set_permissions = AsyncMock(side_effect=self._set_permissions)

    @property
    def _overwrites(self):
        return [SimpleNamespace(id=target_id, type=kind, allow=overwrite.pair()[0].value,
                                deny=overwrite.pair()[1].value)
                for (kind, target_id), overwrite in self.permissions.items()]

    def overwrites_for(self, target):
        source = self.permissions.get((target.kind, target.id), discord.PermissionOverwrite())
        return discord.PermissionOverwrite.from_pair(*source.pair())

    async def _set_permissions(self, target, *, overwrite, reason):
        key = (target.kind, target.id)
        if overwrite is None:
            self.permissions.pop(key, None)
        else:
            self.permissions[key] = overwrite


class Category:
    def __init__(self, channels):
        self.channels = channels


class VoiceLockTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path.cwd() / f'voice-test-{uuid.uuid4().hex}.json'
        self.addCleanup(lambda: self.path.unlink(missing_ok=True))
        self.addCleanup(lambda: self.path.with_name(self.path.name + '.tmp').unlink(missing_ok=True))
        self.path_patch = patch.object(locks, 'STATE_PATH', self.path)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        for name, value in [('VoiceChannel', Voice), ('StageChannel', Voice), ('CategoryChannel', Category)]:
            p = patch.object(locks.discord, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.everyone = SimpleNamespace(id=1, kind=0)
        self.allowed = SimpleNamespace(id=2, kind=0)
        self.denied = SimpleNamespace(id=3, kind=0)
        self.channel = Voice(55, 1)
        self.channel.permissions[(0, 1)] = discord.PermissionOverwrite(view_channel=True, connect=None)
        self.channel.permissions[(0, 2)] = discord.PermissionOverwrite(view_channel=True, connect=True)
        self.channel.permissions[(0, 3)] = discord.PermissionOverwrite(view_channel=True, connect=False)
        roles = {role.id: role for role in (self.everyone, self.allowed, self.denied)}
        self.guild = SimpleNamespace(default_role=self.everyone, get_channel=lambda _: Category([self.channel]), get_role=roles.get,
                                     get_member=lambda _: None, fetch_member=AsyncMock(),
                                     fetch_channels=AsyncMock(side_effect=RuntimeError('unsupported channel type 20')),
                                     fetch_channel=AsyncMock(return_value=self.channel))

    async def test_lock_and_restart_safe_restore_preserve_prior_permissions(self):
        self.assertEqual(await locks.lock_channels(self.guild), (1, 0))
        self.guild.fetch_channels.assert_not_awaited()
        for role in (self.everyone, self.allowed, self.denied):
            self.assertFalse(self.channel.overwrites_for(role).connect)
            self.assertTrue(self.channel.overwrites_for(role).view_channel)
        self.assertEqual(await locks.lock_channels(self.guild), (1, 0))
        self.assertEqual(await locks.unlock_channels(self.guild), (0, 0))
        self.assertIsNone(self.channel.overwrites_for(self.everyone).connect)
        self.assertTrue(self.channel.overwrites_for(self.allowed).connect)
        self.assertFalse(self.channel.overwrites_for(self.denied).connect)
        self.assertEqual(locks.load_state(), {})

    async def test_manual_changes_while_locked_are_preserved(self):
        await locks.lock_channels(self.guild)
        self.channel.permissions[(0, 1)].connect = True
        await locks.unlock_channels(self.guild)
        self.assertTrue(self.channel.overwrites_for(self.everyone).connect)

    async def test_backup_failure_does_not_modify_permissions(self):
        with patch.object(locks, 'save_state', side_effect=OSError('no storage')):
            with self.assertRaises(OSError):
                await locks.lock_channels(self.guild)
        self.channel.set_permissions.assert_not_awaited()


if __name__ == '__main__':
    unittest.main()

