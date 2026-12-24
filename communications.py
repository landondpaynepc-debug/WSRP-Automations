"""Track ER:LC players who are absent from Discord voice communications."""
import re
import os
import asyncio
import logging

import aiohttp

PLAYER_NAME = re.compile(r"^[A-Za-z0-9_]{3,20}$")
GRACE_SECONDS = 60
JAIL_SECONDS = 300
MAX_SAMPLE_GAP = 40
EXEMPT_ROLES = {1579407241818415246, 1584120232845254666}
DOCK_REQUEST_SPACING = 1.2
_dock_lock = asyncio.Lock()
_dock_next_request = 0.0


def member_names(member):
    return {value.casefold() for value in (member.display_name, member.name, getattr(member, "global_name", None))
            if isinstance(value, str) and value.strip()}


def is_exempt(member):
    return any(role.id in EXEMPT_ROLES for role in member.roles)


def exempt_names(guild):
    names = set()
    for member in guild.members:
        if not member.bot and is_exempt(member):
            names.update(member_names(member))
    return names


def voice_names(guild):
    """Collect human voice participants' server nicknames."""
    names = set()
    for channel in [*guild.voice_channels, *guild.stage_channels]:
        for member in channel.members:
            if getattr(member, "bot", False):
                continue
            nickname = getattr(member, "nick", None)
            if isinstance(nickname, str) and nickname.strip():
                names.add(nickname.casefold())
    return names


def in_voice(username, names):
    # Match a complete Roblox username within nicknames such as "1A-01 | User".
    pattern = re.compile(r"(?<![a-z0-9_])" + re.escape(username.casefold()) + r"(?![a-z0-9_])")
    return any(pattern.search(name) for name in names)


async def linked_status(guild, player_id):
    """Return (exempt, in_voice), or None if Dock cannot reliably answer."""
    global _dock_next_request
    key = os.getenv("DOCK_API_KEY")
    if not key:
        return None
    try:
        async with _dock_lock:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
                for attempt in range(2):
                    loop = asyncio.get_running_loop()
                    wait = _dock_next_request - loop.time()
                    if wait > 5:
                        return None
                    if wait > 0:
                        await asyncio.sleep(wait)
                    _dock_next_request = loop.time() + DOCK_REQUEST_SPACING
                    async with session.get("https://api.docksys.xyz/v2/roblox",
                                           params={"robloxId": str(player_id), "guildId": str(guild.id)},
                                           headers={"Authorization": f"Bearer {key}"}, allow_redirects=False) as response:
                        if response.status == 404:
                            return False, False
                        if response.status == 429:
                            try:
                                retry_after = min(300.0, max(DOCK_REQUEST_SPACING, float(response.headers.get("Retry-After", "1.2"))))
                            except (TypeError, ValueError):
                                retry_after = DOCK_REQUEST_SPACING
                            _dock_next_request = max(_dock_next_request, loop.time() + retry_after)
                            if attempt == 0 and retry_after <= 5:
                                continue
                            logging.getLogger("discord.client").warning("Dock communications lookup was rate limited")
                            return None
                        if response.status != 200:
                            logging.getLogger("discord.client").warning("Dock communications lookup returned HTTP %s", response.status)
                            return None
                        payload = await response.json(content_type=None)
                        break
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or str(data.get("robloxId")) != str(player_id):
        logging.getLogger("discord.client").warning("Dock communications lookup returned unexpected data: data_type=%s keys=%s id_matches=%s",
                    type(data).__name__, list(data.keys()) if isinstance(data, dict) else [],
                    isinstance(data, dict) and str(data.get("robloxId")) == str(player_id))
        return None
    ids = data.get("discordIds")
    if not isinstance(ids, list) or any(not str(i).isdecimal() for i in ids):
        logging.getLogger("discord.client").warning("Dock communications lookup returned unexpected discordIds: type=%s", type(ids).__name__)
        return None
    members = [guild.get_member(int(i)) for i in ids]
    members = [member for member in members if member is not None and not member.bot]
    return (any(is_exempt(member) for member in members),
            any(member.voice and member.voice.channel for member in members))


class CommunicationsMonitor:
    def __init__(self):
        self.last_observation = None
        self.pending = {}

    def reset(self):
        self.last_observation = None
        self.pending.clear()

    def observe(self, snapshot, names, exemptions=()):
        observed = snapshot.get("_players_observed_at")
        players = snapshot.get("Players")
        if not isinstance(observed, (int, float)) or not isinstance(players, list):
            self.reset()
            return []
        if observed == self.last_observation:
            return []
        if self.last_observation is not None and (observed <= self.last_observation
                                                   or observed - self.last_observation > MAX_SAMPLE_GAP):
            self.pending.clear()
        self.last_observation = observed
        missing = {}
        for player in players:
            if not isinstance(player, dict) or not isinstance(player.get("Player"), str):
                continue
            username, separator, player_id = player["Player"].rpartition(":")
            if not separator or not PLAYER_NAME.fullmatch(username) or not player_id.isdecimal():
                continue
            if not in_voice(username, names) and not in_voice(username, exemptions):
                missing[player_id] = username
        for player_id in set(self.pending) - set(missing):
            del self.pending[player_id]
        actions = []
        for player_id, username in missing.items():
            state = self.pending.setdefault(player_id, {"since": observed, "warned_at": None,
                                                        "jailed": False, "retry_at": 0})
            if observed < state["retry_at"] or state["jailed"]:
                continue
            if state["warned_at"] is None and observed - state["since"] >= GRACE_SECONDS:
                actions.append((player_id, username, "warn"))
            elif state["warned_at"] is not None and observed - state["warned_at"] >= JAIL_SECONDS:
                actions.append((player_id, username, "jail"))
        return actions

    def complete(self, player_id, action, success, completed_at, retry_at=0):
        state = self.pending.get(player_id)
        if state is not None:
            if success:
                if action == "warn":
                    state["warned_at"] = completed_at
                elif action == "jail":
                    state["jailed"] = True
            else:
                state["retry_at"] = retry_at
