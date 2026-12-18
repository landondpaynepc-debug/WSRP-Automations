"""Temporarily restrict voice connections for a session shutdown."""
import asyncio
import json
import logging
import os
from pathlib import Path

import discord

CATEGORY_ID = 1582200934962962462
STATE_PATH = Path(os.getenv("VOICE_SESSION_LOCK_STATE", "/var/data/session-voice-lock.json"))
CONNECT_BIT = discord.Permissions.VALID_FLAGS["connect"]
guard = asyncio.Lock()
log = logging.getLogger(__name__)


def load_state():
    if not STATE_PATH.exists():
        return {}
    data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("channels"), dict):
        raise ValueError("Voice lock recovery data is invalid")
    return data["channels"]


def save_state(channels):
    if not STATE_PATH.parent.is_dir():
        raise OSError("Voice lock storage is unavailable")
    temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump({"version": 1, "channels": channels}, stream, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, STATE_PATH)


def targets_for_lock(channel, everyone_id):
    """Record @everyone and explicit connect allows; leave existing denies alone."""
    result = {}
    for overwrite in channel._overwrites:
        key = f"{overwrite.type}:{overwrite.id}"
        if overwrite.id == everyone_id and overwrite.type == 0:
            if not overwrite.deny & CONNECT_BIT:
                result[key] = True if overwrite.allow & CONNECT_BIT else None
        elif overwrite.allow & CONNECT_BIT:
            result[key] = True
    key = f"0:{everyone_id}"
    if not any(item.id == everyone_id and item.type == 0 for item in channel._overwrites):
        result[key] = None
    return result


async def resolve_target(guild, key):
    kind, raw_id = key.split(":", 1)
    target_id = int(raw_id)
    if kind == "0":
        return guild.get_role(target_id)
    if kind != "1":
        raise ValueError("Invalid voice lock target")
    member = guild.get_member(target_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(target_id)
    except discord.NotFound:
        return None


async def change_connect(channel, target, value):
    overwrite = channel.overwrites_for(target)
    if overwrite.connect is value:
        return
    overwrite.connect = value
    await channel.set_permissions(target, overwrite=None if overwrite.is_empty() else overwrite,
                                  reason="Carolina Roleplay session voice lock")


async def lock_channels(guild):
    async with guard:
        category = guild.get_channel(CATEGORY_ID)
        if not isinstance(category, discord.CategoryChannel):
            raise ValueError("The session voice category was not found")
        candidates = [channel for channel in category.channels
                      if isinstance(channel, (discord.VoiceChannel, discord.StageChannel))]
        # Fetch only known voice channels: another channel in the guild may have
        # a Discord type that this discord.py version cannot deserialize.
        voices = [await guild.fetch_channel(channel.id) for channel in candidates]
        saved = load_state()
        for channel in voices:
            additions = targets_for_lock(channel, guild.default_role.id)
            if additions:
                records = saved.setdefault(str(channel.id), {})
                for target, previous in additions.items():
                    records.setdefault(target, previous)
        save_state(saved)  # Save recovery data before changing any permissions.
        failures = []
        for channel in voices:
            for key in saved.get(str(channel.id), {}):
                try:
                    target = await resolve_target(guild, key)
                    if target is not None:
                        await change_connect(channel, target, False)
                except (discord.HTTPException, ValueError):
                    log.exception("Could not lock voice channel %s", channel.id)
                    failures.append(channel.id)
        return len(voices), len(set(failures))


async def unlock_channels(guild):
    async with guard:
        saved = load_state()
        failures = set()
        for raw_channel_id, records in list(saved.items()):
            try:
                channel = await guild.fetch_channel(int(raw_channel_id))
            except discord.NotFound:
                del saved[raw_channel_id]
                save_state(saved)
                continue
            except discord.HTTPException:
                failures.add(raw_channel_id)
                continue
            for key, previous in list(records.items()):
                try:
                    target = await resolve_target(guild, key)
                    if target is not None:
                        current = channel.overwrites_for(target).connect
                        # Do not undo an intervening manual permission change.
                        if current is False:
                            await change_connect(channel, target, previous)
                    del records[key]
                    save_state(saved)
                except (discord.HTTPException, ValueError):
                    log.exception("Could not unlock voice channel %s", raw_channel_id)
                    failures.add(raw_channel_id)
            if not records:
                del saved[raw_channel_id]
                save_state(saved)
        return len(saved), len(failures)

