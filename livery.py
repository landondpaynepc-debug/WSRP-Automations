"""Track Police and Sheriff vehicles that have no livery."""
import re

PLAYER_NAME = re.compile(r"^[A-Za-z0-9_]{3,20}$")
REQUIRED_TEAMS = {"police", "sheriff"}
MISSING_TEXTURES = {"", "none", "no livery", "no texture", "unmarked", "standard", "undercover"}
GRACE_SECONDS = 60
MAX_SAMPLE_GAP = 40


def missing_livery_owners(snapshot):
    """Return only players with a single, explicitly unmarked spawned vehicle."""
    players = snapshot.get("Players")
    vehicles = snapshot.get("Vehicles")
    if not isinstance(players, list) or not isinstance(vehicles, list):
        return None
    by_name = {}
    for player in players:
        if not isinstance(player, dict) or str(player.get("Team", "")).strip().casefold() not in REQUIRED_TEAMS:
            continue
        value = player.get("Player")
        if not isinstance(value, str) or ":" not in value:
            continue
        name, player_id = value.rsplit(":", 1)
        if not PLAYER_NAME.fullmatch(name) or not player_id.isdecimal():
            continue
        by_name[name.casefold()] = (name, player_id, player["Team"])
    owned = {}
    for vehicle in vehicles:
        if not isinstance(vehicle, dict) or not isinstance(vehicle.get("Owner"), str):
            continue
        owner = vehicle["Owner"].strip().casefold()
        if owner in by_name:
            owned.setdefault(owner, []).append(vehicle)
    result = {}
    for owner, cars in owned.items():
        if len(cars) != 1:
            continue
        car = cars[0]
        if "Texture" not in car:
            continue
        texture = car["Texture"]
        if texture is not None and (not isinstance(texture, str) or texture.strip().casefold() not in MISSING_TEXTURES):
            continue
        name, player_id, team = by_name[owner]
        model = car.get("Name")
        if not isinstance(model, str) or not model.strip():
            continue
        fingerprint = (team.casefold(), model, str(car.get("Plate") or ""))
        result[player_id] = (name, fingerprint)
    return result


class LiveryMonitor:
    def __init__(self):
        self.last_observation = None
        self.pending = {}

    def observe(self, snapshot):
        observed = snapshot.get("_livery_observed_at")
        owners = missing_livery_owners(snapshot)
        if not isinstance(observed, (int, float)) or owners is None:
            self.pending.clear()
            self.last_observation = None
            return []
        if observed == self.last_observation:
            return []
        if self.last_observation is not None and (observed <= self.last_observation or observed - self.last_observation > MAX_SAMPLE_GAP):
            self.pending.clear()
        self.last_observation = observed
        for player_id in set(self.pending) - set(owners):
            del self.pending[player_id]
        actions = []
        for player_id, (name, fingerprint) in owners.items():
            state = self.pending.get(player_id)
            if state is None or state["fingerprint"] != fingerprint:
                state = {"fingerprint": fingerprint, "since": observed, "notified": False, "finished": False, "retry_at": 0}
                self.pending[player_id] = state
            if not state["finished"] and observed - state["since"] >= GRACE_SECONDS and observed >= state["retry_at"]:
                actions.append((player_id, name, "wanted" if state["notified"] else "message"))
        return actions

    def complete(self, player_id, action, success, retry_at=0):
        state = self.pending.get(player_id)
        if state is None:
            return
        if success:
            if action == "message":
                state["notified"] = True
            elif action == "wanted":
                state["finished"] = True
        else:
            state["retry_at"] = retry_at
