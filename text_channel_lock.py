"""Temporarily lock a text channel while preserving its permission overwrites."""
import asyncio
import json
import os
from pathlib import Path

import discord

STATE_PATH = Path(os.getenv("TEXT_CHANNEL_LOCK_STATE", "/var/data/text-channel-locks.json"))
SEND_BIT = discord.Permissions.VALID_FLAGS["send_messages"]
guard = asyncio.Lock()


def load_state():
    if not STATE_PATH.exists():
        return {}
    data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("channels"), dict):
        raise ValueError("Channel lock recovery data is invalid")
    return data["channels"]


def save_state(channels):
    if not STATE_PATH.parent.is_dir():
        raise OSError("Channel lock storage is unavailable")
    temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump({"version": 1, "channels": channels}, stream, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, STATE_PATH)


async def resolve_target(guild, key):
    kind, raw_id = key.split(":", 1)
    if kind == "0":
        return guild.get_role(int(raw_id))
    if kind != "1":
        raise ValueError("Invalid permission target")
    member = guild.get_member(int(raw_id))
    if member is not None:
        return member
    try:
        return await guild.fetch_member(int(raw_id))
    except discord.NotFound:
        return None


async def set_send(channel, target, value, reason):
    overwrite = channel.overwrites_for(target)
    if overwrite.send_messages is value:
        return
    overwrite.send_messages = value
    await channel.set_permissions(target, overwrite=None if overwrite.is_empty() else overwrite, reason=reason)


async def lock(channel, actor):
    async with guard:
        guild = channel.guild
        channel = await guild.fetch_channel(channel.id)
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Use this command in a text channel.")
        saved = load_state()
        key = str(channel.id)
        if key in saved:
            raise ValueError("This channel already has an active lock.")
        everyone = guild.default_role
        # A member overwrite keeps the moderator and bot able to communicate.
        exceptions = {actor.id: actor, guild.me.id: guild.me}
        records = {}
        for entry in channel._overwrites:
            target_key = f"{entry.type}:{entry.id}"
            previous = True if entry.allow & SEND_BIT else False if entry.deny & SEND_BIT else None
            if entry.type == 0 and entry.id == everyone.id:
                if previous is not False:
                    records[target_key] = {"previous": previous, "locked": False}
            elif entry.type == 1 and entry.id in exceptions:
                if previous is not True:
                    records[target_key] = {"previous": previous, "locked": True}
            elif previous is True:
                records[target_key] = {"previous": True, "locked": False}
        default_key = f"0:{everyone.id}"
        if not any(e.type == 0 and e.id == everyone.id for e in channel._overwrites):
            records[default_key] = {"previous": None, "locked": False}
        for member_id in exceptions:
            member_key = f"1:{member_id}"
            if not any(e.type == 1 and e.id == member_id for e in channel._overwrites):
                records[member_key] = {"previous": None, "locked": True}
        saved[key] = records
        save_state(saved)  # Write recovery information before changing permissions.
        for target_key, record in records.items():
            target = await resolve_target(guild, target_key)
            if target is not None:
                await set_send(channel, target, record["locked"], f"Channel locked by {actor.id}")


async def unlock(channel, actor):
    async with guard:
        guild = channel.guild
        channel = await guild.fetch_channel(channel.id)
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Use this command in a text channel.")
        saved = load_state()
        key = str(channel.id)
        if key not in saved:
            raise ValueError("There is no saved lock for this channel.")
        records = saved[key]
        for target_key, record in list(records.items()):
            target = await resolve_target(guild, target_key)
            if target is not None and channel.overwrites_for(target).send_messages is record["locked"]:
                await set_send(channel, target, record["previous"], f"Channel unlocked by {actor.id}")
            del records[target_key]
            save_state(saved)
        del saved[key]
        save_state(saved)
