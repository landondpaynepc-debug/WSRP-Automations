"""Track ER:LC players who are absent from Discord voice communications."""
import re

PLAYER_NAME = re.compile(r"^[A-Za-z0-9_]{3,20}$")
GRACE_SECONDS = 60
MAX_SAMPLE_GAP = 40


def voice_names(guild):
    """Collect human voice participants' visible and account names."""
    names = set()
    for channel in [*guild.voice_channels, *guild.stage_channels]:
        for member in channel.members:
            if getattr(member, "bot", False):
                continue
            for value in (member.display_name, member.name, getattr(member, "global_name", None)):
                if isinstance(value, str) and value.strip():
                    names.add(value.casefold())
    return names


def in_voice(username, names):
    # Match a complete Roblox username within nicknames such as "1A-01 | User".
    pattern = re.compile(r"(?<![a-z0-9_])" + re.escape(username.casefold()) + r"(?![a-z0-9_])")
    return any(pattern.search(name) for name in names)


class CommunicationsMonitor:
    def __init__(self):
        self.last_observation = None
        self.pending = {}

    def reset(self):
        self.last_observation = None
        self.pending.clear()

    def observe(self, snapshot, names):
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
            if not in_voice(username, names):
                missing[player_id] = username
        for player_id in set(self.pending) - set(missing):
            del self.pending[player_id]
        actions = []
        for player_id, username in missing.items():
            state = self.pending.setdefault(player_id, {"since": observed, "sent": False, "retry_at": 0})
            if not state["sent"] and observed - state["since"] >= GRACE_SECONDS and observed >= state["retry_at"]:
                actions.append((player_id, username))
        return actions

    def complete(self, player_id, success, retry_at=0):
        state = self.pending.get(player_id)
        if state is not None:
            if success:
                state["sent"] = True
            else:
                state["retry_at"] = retry_at

