"""Persist session-vote member IDs so voters can be mentioned at startup."""
import json
import os
from pathlib import Path

STATE_PATH = Path(os.getenv("SESSION_VOTES_STATE", "/var/data/session-voters.json"))


def load():
    if not STATE_PATH.exists():
        return {}
    data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("polls"), dict):
        raise ValueError("Invalid saved session votes")
    if any(not key.isdigit() or not isinstance(voters, list)
           or any(not isinstance(member_id, int) or member_id <= 0 for member_id in voters)
           for key, voters in data["polls"].items()):
        raise ValueError("Invalid saved session voter entries")
    return data["polls"]


def save(polls):
    if not STATE_PATH.parent.is_dir():
        raise OSError("Session vote storage is unavailable")
    temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump({"version": 1, "polls": polls}, stream, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, STATE_PATH)


def add(post_id, member_id):
    polls = load()
    voters = polls.setdefault(str(post_id), [])
    if member_id not in voters:
        voters.append(member_id)
        save(polls)


def remove(post_id, member_id):
    polls = load()
    voters = polls.get(str(post_id), [])
    if member_id in voters:
        voters.remove(member_id)
        if not voters:
            polls.pop(str(post_id), None)
        save(polls)


def voters(post_id):
    return list(load().get(str(post_id), []))


def clear(post_id):
    polls = load()
    if polls.pop(str(post_id), None) is not None:
        save(polls)

