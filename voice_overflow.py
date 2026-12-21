"""Create and remove numbered overflow voice channels."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re

import discord

import voice_session_lock

BASES = {
    1584119845182640308: "Civilian",
    1582201596480192614: "scene",
    1582201823190851734: "business vc",
    1582201443128053852: "Traffic stop",
}
MAX_CHANNELS = 4
STATE_PATH = Path(os.getenv("VOICE_OVERFLOW_STATE", "/var/data/voice-overflow.json"))
log = logging.getLogger(__name__)


def name_prefix(base):
    match = re.fullmatch(r"(.*?)(1)\s*", base.name)
    return match.group(1) if match else BASES[base.id] + " "


class OverflowManager:
    def __init__(self):
        self.channels = {}
        self.created = {}
        self.deleted = set()
        self.guard = asyncio.Lock()
        self.storage_error = None

    def start(self):
        try:
            if STATE_PATH.exists():
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("channels"), dict):
                    raise ValueError("Invalid overflow voice channel data")
                for key, value in data["channels"].items():
                    if not key.isdigit() or not isinstance(value, dict) or value.get("base") not in BASES:
                        raise ValueError("Invalid overflow voice channel record")
                self.channels = data["channels"]
        except (OSError, ValueError, TypeError):
            self.storage_error = "Overflow voice channel storage is unavailable"
            log.exception("Could not load overflow voice channel state")

    def save(self):
        if self.storage_error or not STATE_PATH.parent.is_dir():
            raise OSError("Overflow voice channel storage is unavailable")
        temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            json.dump({"version": 1, "channels": self.channels}, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, STATE_PATH)

    async def remove_empty(self, guild, channel, *, allow_unused=False):
        key = str(channel.id)
        record = self.channels.get(key)
        if not record or (not allow_unused and not record.get("used")) or channel.members:
            return
        # Fetch the channel again to avoid deleting a full channel because of a stale object.
        current = guild.get_channel(channel.id) or self.created.get(channel.id)
        if current is None:
            return
        if current.members:
            return
        async with voice_session_lock.guard:
            if current.members:
                return
            try:
                await current.delete(reason="Remove empty temporary voice channel")
            except discord.NotFound:
                pass
            self.channels.pop(key, None)
            self.created.pop(channel.id, None)
            self.deleted.add(channel.id)
            self.save()
            log.info("Removed empty overflow voice channel %s", channel.id)
            try:
                lock_state = voice_session_lock.load_state()
                if key in lock_state:
                    del lock_state[key]
                    voice_session_lock.save_state(lock_state)
            except (OSError, ValueError):
                log.exception("Could not remove deleted channel from session lock state")

    def group_has_members(self, guild, base_id):
        base = guild.get_channel(base_id)
        if base is None:
            return True
        prefix = name_prefix(base)
        candidates = {channel.id: channel for channel in guild.voice_channels if channel.id not in self.deleted}
        candidates.update({channel_id: channel for channel_id, channel in self.created.items()
                           if channel_id not in self.deleted})
        candidates[base.id] = base
        names = {f"{prefix}{number}".casefold() for number in range(1, MAX_CHANNELS + 1)}
        return any(channel.category_id == base.category_id and channel.name.casefold() in names and channel.members
                   for channel in candidates.values())

    async def cleanup_empty_group(self, guild, base_id):
        if self.group_has_members(guild, base_id):
            return
        for raw_id, record in list(self.channels.items()):
            if record["base"] != base_id or self.group_has_members(guild, base_id):
                continue
            channel = guild.get_channel(int(raw_id)) or self.created.get(int(raw_id))
            if channel is not None and not channel.members:
                try:
                    await self.remove_empty(guild, channel, allow_unused=True)
                except (discord.HTTPException, OSError, ValueError):
                    log.exception("Could not remove empty overflow voice channel %s", raw_id)

    def group_slots(self, guild, base_id):
        base = guild.get_channel(base_id)
        if not isinstance(base, discord.VoiceChannel):
            return None, {}
        prefix = name_prefix(base)
        slots = {1: [base]}
        candidates = {channel.id: channel for channel in guild.voice_channels if channel.id not in self.deleted}
        candidates.update({channel_id: channel for channel_id, channel in self.created.items()
                           if channel_id not in self.deleted})
        for channel in candidates.values():
            if channel.id == base.id or channel.category_id != base.category_id:
                continue
            for number in range(2, MAX_CHANNELS + 1):
                if channel.name.casefold() == f"{prefix}{number}".casefold():
                    slots.setdefault(number, []).append(channel)
        return base, slots

    async def cleanup_unneeded_spares(self, guild, base_id):
        base, slots = self.group_slots(guild, base_id)
        if base is None:
            return
        for number in range(MAX_CHANNELS, 1, -1):
            if any(previous.members for previous in slots.get(number - 1, [])):
                continue
            for channel in slots.get(number, []):
                if str(channel.id) not in self.channels or channel.members:
                    continue
                try:
                    await self.remove_empty(guild, channel, allow_unused=True)
                except (discord.HTTPException, OSError, ValueError):
                    log.exception("Could not remove unneeded overflow voice channel %s", channel.id)

    async def create_next(self, guild, base_id):
        base, slots = self.group_slots(guild, base_id)
        if base is None or sum(len(channels) for channels in slots.values()) >= MAX_CHANNELS:
            return
        number = next((number for number in range(2, MAX_CHANNELS + 1) if number not in slots), None)
        if number is None:
            return
        previous = next((channel for channel in slots.get(number - 1, []) if channel.members), None)
        if previous is None:
            return
        prefix = name_prefix(base)
        # Refuse to create a channel if the ownership record cannot be persisted.
        self.save()
        async with voice_session_lock.guard:
            lock_state = voice_session_lock.load_state()
            clone = await base.clone(name=f"{prefix}{number}", reason="Create numbered overflow voice channel")
            key = str(clone.id)
            log.info("Created overflow voice channel %s for %s", clone.id, base_id)
            self.created[clone.id] = clone
            self.channels[key] = {"base": base_id, "used": False}
            try:
                self.save()
                if str(base_id) in lock_state:
                    lock_state[key] = dict(lock_state[str(base_id)])
                    voice_session_lock.save_state(lock_state)
            except (OSError, ValueError):
                log.exception("Could not persist overflow channel %s; removing it", clone.id)
                if not clone.members:
                    try:
                        await clone.delete(reason="Could not save temporary voice channel state")
                        self.channels.pop(key, None)
                        self.created.pop(clone.id, None)
                        self.deleted.add(clone.id)
                        self.save()
                    except (discord.HTTPException, OSError):
                        log.exception("Could not remove untracked overflow channel %s", clone.id)
                raise
        try:
            await clone.move(after=previous, category=base.category, reason="Place overflow voice channel below its group")
        except (discord.HTTPException, ValueError):
            log.exception("Could not position overflow voice channel %s", clone.id)

    async def handle(self, guild, before, after):
        if self.storage_error or getattr(before, "id", None) == getattr(after, "id", None):
            return
        async with self.guard:
            previous_record = self.channels.get(str(before.id)) if before else None
            previous_base = (previous_record["base"] if previous_record else before.id
                             if before and before.id in BASES else None)
            next_record = self.channels.get(str(after.id)) if after else None
            next_base = (next_record["base"] if next_record else after.id
                         if after and after.id in BASES else None)
            if before and str(before.id) in self.channels:
                await self.remove_empty(guild, before)
            if previous_base is not None and previous_base != next_base:
                await self.cleanup_empty_group(guild, previous_base)
            if previous_base is not None:
                await self.cleanup_unneeded_spares(guild, previous_base)
            if not after:
                return
            record = self.channels.get(str(after.id))
            if record:
                if not record.get("used"):
                    record["used"] = True
                    self.save()
                base_id = record["base"]
            elif after.id in BASES:
                base_id = after.id
            else:
                return
            if base_id != previous_base:
                await self.cleanup_unneeded_spares(guild, base_id)
            await self.create_next(guild, base_id)

    async def reconcile(self, guild):
        if self.storage_error:
            return
        async with self.guard:
            for raw_id, record in list(self.channels.items()):
                channel = guild.get_channel(int(raw_id))
                if channel is None:
                    self.channels.pop(raw_id, None)
                    self.save()
                elif not record.get("used") and channel.members:
                    record["used"] = True
                    self.save()
                elif record.get("used") and not channel.members:
                    try:
                        await self.remove_empty(guild, channel)
                    except (discord.HTTPException, OSError, ValueError):
                        log.exception("Could not remove empty overflow voice channel %s", raw_id)
            for base_id in {record["base"] for record in self.channels.values()}:
                await self.cleanup_empty_group(guild, base_id)
                await self.cleanup_unneeded_spares(guild, base_id)

