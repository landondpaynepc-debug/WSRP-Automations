import asyncio
import base64
import hashlib
import time
from urllib.parse import quote

import aiohttp
import io
import json
import logging
import os
from pathlib import Path
import re
from datetime import datetime

import discord
import edge_tts
import imageio_ffmpeg
from aiohttp import web

import moderation
import onboarding
import career
import polls
import membercount
import staff_commands
import voice_session_lock
import voice_overflow
import global_moderation
import giveaways
import staff_info
import session_votes
import server_logs
import session_boost
import purchase_claims
import communications
import emergency_911
import priority
from livery import LiveryMonitor
from verification import NEW_MEMBER, VerificationError, VerificationPanel, records, roblox, verification_command, refresh_verification_banner, deliver_panel

GUILD = 1579407108598669435
PRESENCE_INTENT_ENABLED = os.getenv("DISCORD_PRESENCE_INTENT", "").strip().lower() in {"1", "true", "yes", "on"}
DESTINATION = 1579419232490360996
TRANSCRIPTS = 1579420315329765376
WELCOME = 1579409676154576971
PHOTO_CHANNEL = 1579409334410940478
DASHBOARD_CHANNEL = 1579408311378509835
FACULTY_TEAM_CHANNEL = 1582202038652112987
FACULTY_PROMPT = "Hello {username} and thanks for contacting our Faculty Team. Please wait momentarily while we review a few things"
FACULTY_TTS_VOICE = "en-US-GuyNeural"
faculty_voice_lock = asyncio.Lock()
faculty_audio_lock = asyncio.Lock()
faculty_audio_cache = {}


async def faculty_prompt_audio(username):
    prompt = FACULTY_PROMPT.format(username=username)
    if prompt in faculty_audio_cache:
        return faculty_audio_cache[prompt]
    async with faculty_audio_lock:
        if prompt not in faculty_audio_cache:
            audio = io.BytesIO()
            communicator = edge_tts.Communicate(prompt, FACULTY_TTS_VOICE)
            async for chunk in communicator.stream():
                if chunk.get("type") == "audio":
                    audio.write(chunk.get("data", b""))
            if not audio.tell():
                raise RuntimeError("Text-to-speech returned no audio.")
            faculty_audio_cache[prompt] = audio.getvalue()
            if len(faculty_audio_cache) > 32:
                faculty_audio_cache.pop(next(iter(faculty_audio_cache)))
    return faculty_audio_cache[prompt]
DASHBOARD_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/wsrp-dashboard-2026-12.png"
DEPARTMENTS_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/wsrp-departments-2026-12.png"
BOUTIQUE_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/wsrp-boutique-2026-12.png"
WHITELISTED_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-whitelisted-2026-12.png"
DEPARTMENT_LINKS = (
    ("North Carolina Highway Patrol", "<:NCHP:1582950495851651194>", "https://discord.gg/DSEDpg7b7F"),
    ("Mecklenburg County Sheriff's Office", "<:MCSO:1582950328439931021>", "https://discord.gg/zCK6YhvrJJ"),
    ("Charlotte Mecklenburg Police Department", "<:CMPD:1582950426314149938>", "https://discord.gg/GMhmdA5Y4c"),
    ("Charlotte Fire & Rescue", "<:CFD:1582950461399498762>", "https://discord.gg/jw7FMar9w6"),
    ("NC Department Of Transportation", "<:DOT:1582950393279807560>", "https://discord.gg/TyUqZE5VCa"),
)
GROUP_LOCK_URL = "https://www.roblox.com/communities/469039366"
GROUP_LOCK_EMOJI = 1582896966520672277
MEMBER = NEW_MEMBER
TEAMS = {
    "general": ("General Support", 1579408438579044412, "Server questions, technical issues, and help getting started."),
    "management": ("High Rank Support", 1584120834304385065, "Staff concerns and requests that need a high rank."),
    "ownership": ("Board of Directors", 1584120232845254666, "Matters escalated beyond High Rank Support."),
}
LEGACY_TICKET_ROLES = {1579407244787982388, 1579407241818415246}
STAFF_COMMAND_ROLES = LEGACY_TICKET_ROLES | {TEAMS["general"][1]}
BANNER = "https://cdn.discordapp.com/attachments/1478283817528852603/1582910495147425842/r2t8kfp.png"
NO_PINGS = discord.AllowedMentions.none()
opening = set()
closing = set()
log = logging.getLogger("wsrp")
log.setLevel(logging.INFO)


SESSION_REFRESH = "wsrp:sessions:refresh:v1"
SESSION_ALERTS = "wsrp:sessions:alerts:v1"
session_lock = asyncio.Lock()
alert_lock = asyncio.Lock()
session_cache = {}
next_check = 0.0
command_auth_retry_at = 0.0
identity = {}
tracked_sessions = {}
publish_lock = asyncio.Lock()


async def server_snapshot():
    global next_check, session_cache
    async with session_lock:
        now = time.monotonic()
        if now < next_check:
            return session_cache
        next_check = now + 15
        data = {}
        key = os.getenv("ERLC_API_KEY")
        if key:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as client:
                    async with client.get("https://api.erlc.gg/v2/server",
                                          params={"Players": "true", "Queue": "true", "Vehicles": "true"},
                                          headers={"Server-Key": key}, allow_redirects=False) as response:
                        if response.status == 429:
                            next_check = now + max(15, float(response.headers.get("Retry-After", 60)))
                        payload = await response.json(content_type=None)
                        if isinstance(payload, dict):
                            if response.status != 200:
                                log.warning("ER:LC HTTP %s, API code %s", response.status, payload.get("code"))
                            if response.status == 200 and isinstance(payload.get("CurrentPlayers"), int):
                                data = payload
                                if isinstance(payload.get("Players"), list):
                                    data["_players_observed_at"] = now
                                if isinstance(payload.get("Players"), list) and isinstance(payload.get("Vehicles"), list):
                                    data["_livery_observed_at"] = now
                            elif payload.get("code") == 3002:
                                data = {"CurrentPlayers": 0, "Players": []}
            except (aiohttp.ClientError, TimeoutError, ValueError):
                log.warning("ER:LC session request unavailable")
        owner = data.get("OwnerId")
        if owner and (owner != identity.get("OwnerId") or not identity.get("OwnerName")):
            identity.pop("OwnerName", None)
            try:
                identity["OwnerName"] = (await roblox("GET", f"/v1/users/{int(owner)}"))["name"]
            except (VerificationError, KeyError, ValueError, TypeError):
                pass
        identity.update({k: data[k] for k in ("Name", "JoinKey", "OwnerId") if data.get(k)})
        data.update(identity)
        session_cache = data
        return data


SESSION_CHANNEL = 1579409279394521178
last_vote_channel = None
SESSION_ART = {
    "$ssu": "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-ssu-2026-12.png",
    "$ssd": "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-ssd-2026-12.png",
    "$ssv": "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-ssv-2026-12.png",
}
VOTE_PING_ROLES = (1579408438579044412, 1579424813817135184)
VOTE_GOAL = 13
VOTE_STATE = "votes:"
vote_lock = asyncio.Lock()


def vote_allowed_mentions():
    return discord.AllowedMentions(everyone=True, users=False, replied_user=False,
                                   roles=[discord.Object(id=i) for i in VOTE_PING_ROLES])


def vote_token(post_id, member_id):
    digest = hashlib.sha256(f"{post_id}/{member_id}".encode()).digest()
    return base64.urlsafe_b64encode(digest).decode()[:7]


class CastSessionVote(discord.ui.Button):
    def __init__(self, closed=False):
        super().__init__(label="Vote for Session", style=discord.ButtonStyle.primary,
                         custom_id="wsrp:session:cast:v1", disabled=closed)

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with vote_lock:
                post = await interaction.channel.fetch_message(interaction.message.id)
                view = discord.ui.LayoutView.from_message(post, timeout=None)
                counter = next(item for item in view.walk_children() if isinstance(item, discord.ui.Button)
                               and (item.custom_id or "").startswith(VOTE_STATE))
                # Seven-character per-poll fingerprints keep the ballot in Discord across restarts.
                state = counter.custom_id[len(VOTE_STATE):]
                voters = [state[i:i+7] for i in range(0, len(state), 7)]
                button = next(item for item in view.walk_children() if getattr(item, "custom_id", None) == self.custom_id)
                token = vote_token(post.id, interaction.user.id)
                if token in voters:
                    result = "You've already voted for this session."
                elif button.disabled or len(voters) >= VOTE_GOAL:
                    result = "This session vote is closed."
                else:
                    voters.append(token)
                    session_votes.add(post.id, interaction.user.id)
                    try:
                        # Rebuild with live callbacks so voting remains available after each edit.
                        await deliver_panel(post, view=announcement_view("$ssv", voters), allowed_mentions=vote_allowed_mentions())
                    except (discord.HTTPException, ValueError):
                        try:
                            session_votes.remove(post.id, interaction.user.id)
                        except (OSError, ValueError):
                            log.exception("Could not roll back session vote for %s", interaction.user.id)
                        raise
                    result = f"Your vote is in. {len(voters)}/{VOTE_GOAL} members plan to join."
        except (discord.HTTPException, StopIteration, OSError, ValueError):
            result = "I couldn't update that vote. Please try again."
        await interaction.followup.send(result, ephemeral=True)


def announcement_view(command, voters=(), *, member_ids=(), closed=False):
    card = discord.ui.Container()
    card.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(
        SESSION_ART[command], description={"$ssu": "Carolina Roleplay Server Start Up", "$ssv": "Carolina Roleplay Server Vote", "$ssd": "Carolina Roleplay Server Shutdown"}[command]
    )))
    card.add_item(discord.ui.Separator())
    if command == "$ssd":
        card.add_item(discord.ui.TextDisplay("**<:Offline:1586669562940620864> Session Shutdown**\nThe session is closed. Do not join until the next session."))
    elif command == "$ssu":
        pings = ["@here", *(f"<@&{i}>" for i in VOTE_PING_ROLES), *(f"<@{i}>" for i in member_ids)]
        card.add_item(discord.ui.TextDisplay(" ".join(pings)))
        card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay("**🟢 Session Startup**\nCarolina Roleplay is now online. Join the ER:LC server to take part in this session."))
    else:
        mentions = " ".join(f"<@&{role_id}>" for role_id in VOTE_PING_ROLES)
        card.add_item(discord.ui.TextDisplay(f"@here {mentions}"))
        card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay("**<:pastelwhitegamecontroller:1584361529447551186> Session Vote**\nA session vote has begun. Only vote if you plan on joining."))
        card.add_item(discord.ui.ActionRow(
            discord.ui.Button(label=f"Current Voters: {len(voters)}/{VOTE_GOAL}", disabled=True,
                              custom_id=VOTE_STATE + "".join(voters)),
            CastSessionVote(closed=closed or len(voters) >= VOTE_GOAL),
        ))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(card)
    return view


def session_event(post):
    view = discord.ui.LayoutView.from_message(post, timeout=None)
    for item in view.walk_children():
        label = getattr(item, "content", "")
        if label.split("\n", 1)[0].endswith(" Session Startup**"):
            return "$ssu", []
        if label.split("\n", 1)[0].endswith(" Session Shutdown**"):
            return "$ssd", []
        state = getattr(item, "custom_id", "") or ""
        if state.startswith(VOTE_STATE):
            raw = state[len(VOTE_STATE):]
            return "$ssv", [raw[i:i+7] for i in range(0, len(raw), 7)]
    return None, []


async def latest_event(channel, commands, after=None):
    async for post in channel.history(limit=None, after=after, oldest_first=False):
        if post.author.id == channel.guild.me.id and post.components:
            command, voters = session_event(post)
            if command in commands:
                return post, command, voters
    return None, None, []


async def send_livery_command(command):
    """Send an ER:LC command and respect rate limits and authorization backoff."""
    global next_check, command_auth_retry_at
    key = os.getenv("ERLC_API_KEY")
    if not key:
        return False, 300
    async with session_lock:
        now = time.monotonic()
        if now < command_auth_retry_at:
            return False, command_auth_retry_at - now
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as client:
                async with client.post("https://api.erlc.gg/v2/server/command", headers={"Server-Key": key},
                                       json={"command": command}, allow_redirects=False) as response:
                    if response.status == 200:
                        return True, 0
                    if response.status == 429:
                        try:
                            delay = max(15.0, float(response.headers.get("Retry-After", "60")))
                        except ValueError:
                            delay = 60.0
                        next_check = max(next_check, time.monotonic() + delay)
                        log.warning("ER:LC livery command rate limited; waiting %.0f seconds", delay)
                        return False, delay
                    try:
                        detail = await response.json(content_type=None)
                        code = detail.get("code") if isinstance(detail, dict) else None
                    except (ValueError, aiohttp.ClientError):
                        code = None
                    log.warning("ER:LC remote command returned HTTP %s, code %s", response.status, code)
                    if response.status == 403 and str(code) == "4000":
                        command_auth_retry_at = time.monotonic() + 60
                        log.warning("ER:LC remote command authorization failed; check Trusted IP settings")
                        return False, 60
                    return False, 300
        except (aiohttp.ClientError, TimeoutError):
            log.warning("ER:LC livery command could not be confirmed")
            return False, 300


async def shutdown_game():
    key = os.getenv("ERLC_API_KEY")
    if not key:
        return "Staff: the ER:LC key is missing. Player removal could not be confirmed."
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as client:
            async with client.post("https://api.erlc.gg/v2/server/command", headers={"Server-Key": key},
                                   json={"command": ":shutdown"}, allow_redirects=False) as response:
                if 200 <= response.status < 300:
                    return None
                try:
                    payload = await response.json(content_type=None)
                except ValueError:
                    payload = {}
                code = payload.get("code") if isinstance(payload, dict) else None
                if code == 3002:
                    return None
                return f"Staff: ER:LC returned HTTP {response.status} (code {code}). Player removal could not be confirmed."
    except (aiohttp.ClientError, TimeoutError):
        return "Staff: ER:LC did not confirm the shutdown. Check the server before retrying."


async def change_session(message, command):
    channel = message.guild.get_channel(SESSION_CHANNEL)
    if channel is None:
        channel = await message.guild.fetch_channel(SESSION_CHANNEL)
    async with vote_lock:
        try:
            previous, _, _ = await asyncio.wait_for(latest_event(channel, {"$ssd", "$ssu"}), timeout=5)
        except (discord.HTTPException, ValueError, asyncio.TimeoutError):
            log.warning("Could not read session history in channel %s", channel.id)
            previous = None
        poll, tokens = None, []
        sources = [channel, message.channel, last_vote_channel]
        for source in dict.fromkeys(c for c in sources if c):
            cutoff = poll or previous
            if cutoff and source.last_message_id and source.last_message_id <= cutoff.id:
                continue
            try:
                found, _, marks = await asyncio.wait_for(latest_event(source, {"$ssv"}, after=cutoff), timeout=5)
            except (discord.HTTPException, ValueError, asyncio.TimeoutError):
                continue
            if found and (poll is None or found.id > poll.id):
                poll, tokens = found, marks
        if poll is None and last_vote_channel is None and command == "$ssu":
            # After a restart, bound the search for votes posted outside the sessions channel.
            async def recover(source):
                try:
                    return await latest_event(source, {"$ssv"}, after=previous)
                except (discord.HTTPException, ValueError):
                    return None, None, []

            other_channels = [c for c in message.guild.text_channels
                              if c not in sources and c.last_message_id
                              and (previous is None or c.last_message_id > previous.id)
                              and c.permissions_for(message.guild.me).read_message_history]
            tasks = [asyncio.create_task(recover(c)) for c in other_channels]
            if tasks:
                done, pending = await asyncio.wait(tasks, timeout=5)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    found, _, marks = task.result()
                    if found and (poll is None or found.id > poll.id):
                        poll, tokens = found, marks
        ids = []
        if command == "$ssu" and tokens:
            try:
                saved_ids = session_votes.voters(poll.id)
            except (OSError, ValueError, TypeError):
                log.exception("Could not read saved session voters")
                saved_ids = []
            ids = list(dict.fromkeys(member_id for member_id in saved_ids
                                     if isinstance(member_id, int) and vote_token(poll.id, member_id) in tokens))
            remaining = set(tokens) - {vote_token(poll.id, member_id) for member_id in ids}
            if remaining:
                try:
                    if not message.guild.chunked:
                        await message.guild.chunk(cache=True)
                    ids.extend(member.id for member in message.guild.members
                               if vote_token(poll.id, member.id) in remaining and member.id not in ids)
                except (discord.HTTPException, discord.ClientException, asyncio.TimeoutError):
                    log.exception("Could not recover legacy session voters")
        allowed = discord.AllowedMentions(everyone=True, replied_user=False, users=[discord.Object(id=i) for i in ids],
                                          roles=[discord.Object(id=i) for i in VOTE_PING_ROLES])
        await deliver_panel(channel, view=announcement_view(command, member_ids=ids),
                           nonce=message.id, allowed_mentions=allowed if command == "$ssu" else NO_PINGS)
        if command == "$ssu" and poll:
            try:
                session_votes.clear(poll.id)
            except (OSError, ValueError, TypeError):
                log.exception("Could not clear saved session voters")
        warning = None
        try:
            if command == "$ssd":
                affected, failed = await voice_session_lock.lock_channels(message.guild)
                warning = "No voice channels were found in the session category." if not affected else (
                    f"Could not lock {failed} voice channel(s); please check channel permissions." if failed else None
                )
            else:
                _, failed = await voice_session_lock.unlock_channels(message.guild)
                warning = f"Could not restore {failed} voice channel(s); check permissions and retry $ssu." if failed else None
        except (discord.HTTPException, OSError, ValueError):
            log.exception("Could not update session voice permissions for %s", command)
            warning = "I couldn't update session voice permissions. Check my permissions and try the command again."
        if warning:
            try:
                await message.channel.send("Staff: " + warning, allowed_mentions=NO_PINGS, delete_after=60)
            except discord.HTTPException:
                log.warning("Could not send session voice permission warning")
        if command == "$ssd":
            note = await shutdown_game()
            if note:
                log.warning("WSRP shutdown command %s: %s", message.id, note)
        if poll:
            try:
                await deliver_panel(poll, view=announcement_view("$ssv", tokens, closed=True), allowed_mentions=vote_allowed_mentions())
            except discord.HTTPException:
                log.warning("Could not close session vote %s", poll.id)


async def reconcile_session_voice(guild):
    """Reapply the latest session state after a restart without reposting it."""
    try:
        async with vote_lock:
            channel = guild.get_channel(SESSION_CHANNEL)
            if channel is None:
                channel = await guild.fetch_channel(SESSION_CHANNEL)
            _, command, _ = await latest_event(channel, {"$ssd", "$ssu"})
            if command == "$ssd":
                affected, failed = await voice_session_lock.lock_channels(guild)
                log.info("Session voice recovery: locked=%s failed=%s", affected, failed)
            elif command == "$ssu":
                remaining, failed = await voice_session_lock.unlock_channels(guild)
                log.info("Session voice recovery: remaining=%s failed=%s", remaining, failed)
    except (discord.HTTPException, OSError, ValueError, discord.InvalidData):
        log.exception("Could not reconcile session voice permissions after startup")


class SessionRefresh(discord.ui.Button):
    def __init__(self, label="Refresh"):
        styles = {"Online": discord.ButtonStyle.success, "Offline": discord.ButtonStyle.danger}
        super().__init__(label=label, custom_id=SESSION_REFRESH, style=styles.get(label, discord.ButtonStyle.secondary),
                         emoji={"Offline": "🚫", "Online": "🟢"}.get(label, "🔄"))

    async def callback(self, interaction):
        await interaction.response.defer()
        data = await server_snapshot()
        tracked_sessions[interaction.message.id] = await edit_session(interaction.message, data)


class SessionAlerts(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Session Notifications", emoji="📰", custom_id=SESSION_ALERTS)

    async def callback(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        try:
            async with alert_lock:
                role = discord.utils.get(guild.roles, name="Session Notifications")
                if role is None:
                    role = await guild.create_role(name="Session Notifications",
                                                   permissions=discord.Permissions.none(),
                                                   reason="WSRP session notification opt-in")
                if role.permissions.value or role.managed or any(
                    channel.overwrites_for(role).pair()[0].value for channel in guild.channels
                ):
                    result = "Staff need to configure a notification-only role first."
                elif role in interaction.user.roles:
                    await interaction.user.remove_roles(role, reason="Session notification opt-out")
                    result = "Session notifications are off."
                else:
                    await interaction.user.add_roles(role, reason="Session notification opt-in")
                    result = "You'll be notified when staff mention the Session Notifications role."
        except discord.HTTPException:
            result = "I couldn't update your notification role. Please contact staff."
        await interaction.followup.send(result, ephemeral=True)


def session_view(data):
    count = data.get("CurrentPlayers")
    status = "Unavailable" if count is None else ("Online" if count else "Offline")
    code = data.get("JoinKey")
    owner = data.get("OwnerId")
    owner_label = data.get("OwnerName") or owner or "Unavailable"
    players = data.get("Players")
    queue = data.get("Queue")
    staff = sum(p.get("Permission") in {"Server Owner", "Server Co-Owner", "Server Administrator",
                                       "Server Moderator", "Server Helper"} for p in players
               if isinstance(p, dict)) if isinstance(players, list) else "-"
    card = discord.ui.Container()
    card.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(
        "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/wsrp-erlc-2026-12.png", description="Carolina Roleplay Session Info"
    )))
    card.add_item(discord.ui.Separator())
    card.add_item(discord.ui.TextDisplay(
        "Welcome to Carolina Roleplay's session hub. Check here for session announcements "
        "and live updates from our ER:LC server."
    ))
    card.add_item(discord.ui.Separator())
    name = str(data.get("Name", "Unavailable")).replace("`", "`")
    card.add_item(discord.ui.TextDisplay(
        f"**<:pastelwhitegamecontroller:1584361529447551186> In-Game Information**\n**Server Name:** `{name}`\n"
        f"**Join Code:** `{code or 'Unavailable'}`\n**Owner:** `{owner_label}`"
    ))
    card.add_item(discord.ui.Separator())
    for label, value in (("<:membericon:1584361484811640843> Player Count", count if count is not None else "-"),
                         ("<:whitelinkchainicon:1584361407745630208> In Queue", len(queue) if isinstance(queue, list) else "-"),
                         ("<:whiteclipboardicon:1584361432802398228> Staff In-Game", staff)):
        card.add_item(discord.ui.Section(discord.ui.TextDisplay(f"**{label}**"),
                                         accessory=discord.ui.Button(label=str(value), disabled=True)))
    card.add_item(discord.ui.Separator())
    row = discord.ui.ActionRow(SessionRefresh(status))
    if code:
        row.add_item(discord.ui.Button(label="Quick-Join", url="https://policeroleplay.community/join/" + quote(str(code), safe="")))
    else:
        row.add_item(discord.ui.Button(label="Quick-Join", disabled=True))
    row.add_item(SessionAlerts())
    card.add_item(row)
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(card)
    return view


async def edit_session(message, data):
    return await message.edit(view=session_view(data), attachments=[])


async def sync_session(channel, bot_id, *, command_id=None, after=None):
    async with publish_lock:
        posts = []
        async for post in channel.history(limit=None, oldest_first=False, after=after):
            if post.author.id == bot_id and any(
                SESSION_ALERTS in json.dumps(component.to_dict()) for component in post.components
            ):
                posts.append(post)
        if not posts and command_id is None:
            if after is not None:
                tracked_sessions.pop(after.id + 1, None)
            return
        data = await server_snapshot()
        if posts:
            current = await edit_session(posts[0], data)
        else:
            if not channel.permissions_for(channel.guild.me).read_message_history:
                log.warning("Read Message History is required in %s to publish a single session panel", channel.id)
                return
            current = await channel.send(view=session_view(data), allowed_mentions=NO_PINGS, nonce=command_id)
        tracked_sessions[current.id] = current
        removed = 0
        for duplicate in posts[1:]:
            tracked_sessions.pop(duplicate.id, None)
            try:
                await duplicate.delete()
                removed += 1
            except discord.NotFound:
                continue
        if after is None or removed:
            logging.getLogger("discord.client").info(
                "WSRP session panel %s in %s: matched=%s, removed=%s, containers=%s, attachments=%s",
                current.id, channel.id, len(posts), removed, len(current.components), [file.filename for file in current.attachments]
            )


def is_staff(member, role_ids):
    return member.guild_permissions.administrator or any(r.id in role_ids for r in member.roles)


MENU_ID = "wsrp:assistance:team:v1"
BUTTON_PREFIX = "wsrp:assistance:open:v2:"
ICONS = {
    "general": "<:whiteopenbook:1583016979525144617>",
    "management": "<:filledpastelwhiteshiel:1583017211793113108>",
    "ownership": "<:pastelwhitebox:1583017266079997982>",
}


class SupportButton(discord.ui.Button):
    def __init__(self, key):
        super().__init__(style=discord.ButtonStyle.secondary, emoji=ICONS[key],
                         custom_id=BUTTON_PREFIX + key)
        self.team = key

    async def callback(self, interaction):
        if interaction.guild_id == GUILD:
            if self.team == "ownership":
                await interaction.response.send_message(
                    "Board of Directors support is available through ticket escalation.", ephemeral=True)
                return
            await interaction.response.send_modal(Request(self.team))


class DashboardRulesButton(discord.ui.Button):
    def __init__(self, *, label, custom_id, content):
        super().__init__(label=label, style=discord.ButtonStyle.secondary, custom_id=custom_id,
                         emoji=discord.PartialEmoji(name="whitescrollicon", id=1583017124601790465))
        self.rules_content = content

    async def callback(self, interaction):
        heading, _, rules = self.rules_content.partition("\n")
        embed = discord.Embed(
            title=heading.removeprefix("## ").strip(),
            description=rules,
        )
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
            allowed_mentions=NO_PINGS,
        )


class Dashboard(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        game_rules = (
            "## Game Regulations\n"
            "> *The following rules must be followed at all times. There are no exceptions. "
            "Rule violations will result in moderation action.*\n\n"
            "**Rule 1** `-` RDM (Random Death Match): Do not harm or kill other players without a valid roleplay reason.\n\n"
            "**Rule 2** `-` FRP (Fail Roleplay): All scenes must be roleplayed realistically, and you may not do anything unrealistic.\n\n"
            "**Rule 3** `-` VDM (Vehicle Death Match): Do not use vehicles to hit, injure, or kill other players without a valid roleplay reason.\n\n"
            "**Rule 4** `-` NITRP (No Intention To Roleplay): Do not join or act in the server with no intention of roleplaying properly.\n\n"
            "**Rule 5** `-` GTA Driving: Drive realistically at all times and follow traffic laws, avoiding reckless stunts or unrealistic speeds.\n\n"
            "**Rule 6** `-` Whitelisted Usage: Only approved members may use whitelisted vehicles, items, departments, and roles without facing punishment.\n\n"
            "**Rule 7** `-` Leaving To Avoid Punishment: Do not leave the server during a scene or moderation action to avoid consequences.\n\n"
            "**Rule 8** `-` No Fear Roleplay: Show realistic fear when your life is in danger, such as being held at gunpoint.\n\n"
            "**Rule 9** `-` NLR (New Life Rule): After your character dies, forget everything that happened and do not return to the scene.\n\n"
            "**Rule 10** `-` Abusing Game Mechanics: Do not exploit bugs, glitches, or game features to gain an unfair advantage over others."
        )
        discord_rules = (
            "## Discord Regulations\n"
            "> *The following rules must be followed at all times; there are no exceptions. "
            "Rule violations will result in moderation action.*\n\n"
            "**Rule 1** `-` Respect: Treat all members and staff with respect, and do not harass, insult, or bully anyone.\n\n"
            "**Rule 2** `-` Discord ToS: Follow [Discord's Terms of Service](https://discord.com/terms) "
            "and [Community Guidelines](https://discord.com/guidelines) at all times while in this server.\n\n"
            "**Rule 3** `-` Hate Speech: Racism, discrimination, slurs, and any form of hateful language will not be tolerated here.\n\n"
            "**Rule 4** `-` NSFW Content: Do not post sexual, graphic, or otherwise inappropriate content in any channel in this server.\n\n"
            "**Rule 5** `-` Spam: Do not spam messages, emojis, images, or mentions, and avoid excessive caps or flooding the chat.\n\n"
            "**Rule 6** `-` Advertising: Do not advertise other servers or services, including through direct messages.\n\n"
            "**Rule 7** `-` Channel Usage: Keep conversations in the correct channels and read each channel's description before posting.\n\n"
            "**Rule 8** `-` Personal Information: Do not share or request private information, including doxxing, threats, or leaking someone's details.\n\n"
            "**Rule 9** `-` Drama: Keep arguments and personal disputes out of public channels, and open a ticket if you need help.\n\n"
            "**Rule 10** `-` Impersonation: Do not impersonate staff, members, or other communities, or use misleading names and avatars.\n\n"
            "**Rule 11** `-` Ban Evasion: Using alternate accounts to bypass a punishment will result in a permanent ban.\n\n"
            "**Rule 12** `-` Staff Decisions: Follow staff instructions at all times, and open a ticket to appeal rather than arguing publicly."
        )
        group_lock = discord.ui.Button(
            label="Group Lock",
            style=discord.ButtonStyle.link,
            url=GROUP_LOCK_URL,
            emoji=discord.PartialEmoji(name="crp", id=GROUP_LOCK_EMOJI),
        )
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(DASHBOARD_BANNER, description="Carolina Roleplay Dashboard")),
            discord.ui.TextDisplay(
                "Welcome to Carolina Roleplay, where immersive scenes and realistic roleplay create a great experience for everyone. "
                "Choose a button below to review the rules for the game or our Discord community before you join in."
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay("**Regulations & Quick Links**"),
            discord.ui.ActionRow(
                DashboardRulesButton(
                    label="In-Game Regulations",
                    custom_id="wsrp:dashboard:game-rules:v1",
                    content=game_rules,
                ),
                DashboardRulesButton(
                    label="Discord Regulations",
                    custom_id="wsrp:dashboard:discord-rules:v1",
                    content=discord_rules,
                ),
                group_lock,
            ),
            discord.ui.TextDisplay("-# Carolina Roleplay Community Dashboard"),
        ))

def departments_panel():
    links = "\n".join(
        f"{emoji} [**{name}**]({url})" if emoji else f"[**{name}**]({url})"
        for name, emoji, url in DEPARTMENT_LINKS
    )
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(DEPARTMENTS_BANNER, description="Carolina Roleplay Departments")
        ),
        discord.ui.TextDisplay("## Departments\nPick a department to open its Discord invite."),
        discord.ui.Separator(),
        discord.ui.TextDisplay(links),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Carolina Roleplay | Department Links"),
    ))
    return view


BOUTIQUE_STORE_URL = "https://www.roblox.com/games/138334306440684/?tab=store"
BOUTIQUE_PASSES = (
    ("Paid Advertisement - Here Ping", 2130684655),
    ("VIP", 2132580728),
    ("SPGW - No Ping", 2132454282),
    ("SPGW - Everyone Ping", 2129982887),
    ("Queue Skip - Advertisements & Sponsorships", 2132826403),
    ("Paid Advertisement - Everyone Ping", 2129078464),
    ("Premium", 2132322315),
    ("SPGW - Here Ping", 2132064880),
    ("Paid Advertisement - No Ping", 1420740459),
)


class BoutiqueSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="Choose a game pass", custom_id="crp:boutique:pass:v1",
                         options=[discord.SelectOption(label=name, value=str(pass_id))
                                  for name, pass_id in BOUTIQUE_PASSES])

    async def callback(self, interaction):
        selected = next(((name, pass_id) for name, pass_id in BOUTIQUE_PASSES
                         if str(pass_id) == self.values[0]), None)
        if selected is None:
            await interaction.response.send_message("This pass is no longer available. Please open the store.", ephemeral=True)
            return
        name, pass_id = selected
        view = discord.ui.View(timeout=300)
        view.add_item(discord.ui.Button(label="View on Roblox", url=f"https://www.roblox.com/game-pass/{pass_id}/view"))
        await interaction.response.send_message(f"**{name}**", view=view, ephemeral=True, allowed_mentions=NO_PINGS)


class BoutiquePanel(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(
                discord.MediaGalleryItem(BOUTIQUE_BANNER, description="Carolina Roleplay Boutique")
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "Support Carolina Roleplay! Choose a game pass below to view it on Roblox, "
                "or open the full store to browse all available passes."
            ),
            discord.ui.Separator(),
            discord.ui.ActionRow(BoutiqueSelect()),
            discord.ui.ActionRow(discord.ui.Button(label="Open Store", url=BOUTIQUE_STORE_URL),
                                 purchase_claims.ClaimPurchase()),
            discord.ui.Separator(),
            discord.ui.TextDisplay("-# Carolina Roleplay | Boutique"),
        ))


def boutique_panel():
    return BoutiquePanel()


def unwhitelisted_rules():
    return (
        "## Unwhitelisted Regulations\n"
        "All unwhitelisted personnel must follow these regulations while on duty.\n\n"
        "### Law Enforcement Regulations\n"
        "- Only the **2015 Bullhorn Prancer** and **2019 Falcon Interceptor Utility** are permitted.\n"
        "- All vehicles must have a wrap-around push bar.\n"
        "- Side runners and grapplers are prohibited.\n"
        "- Excessive or unrealistic emergency lighting is prohibited.\n"
        "- Ghosted, undercover, and unmarked vehicles are prohibited.\n"
        "- All vehicles must display an approved police livery.\n"
        "- All unwhitelisted LEO personnel must use a custom **4##** callsign, choosing any two digits (for example, 401 or 427).\n\n"
        "### Fire Department Regulations\n"
        "- **F-##** — Unwhitelisted firefighters.\n"
        "- All firefighters must use approved uniforms and vehicles.\n"
        "- Realistic emergency response and proper equipment usage are required.\n\n"
        "### General Regulations\n"
        "- All personnel must follow server rules and maintain realistic roleplay.\n"
        "- Abuse of emergency equipment or departmental authority is prohibited.\n"
        "- Personnel must follow instructions from staff and department supervisors.\n"
        "- Failure to comply may result in disciplinary action."
    )


def whitelisted_panel():
    rules = unwhitelisted_rules()
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.MediaGallery(
            discord.MediaGalleryItem(WHITELISTED_BANNER, description="Carolina Roleplay Whitelisted Regulations")
        ),
        discord.ui.TextDisplay(rules),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Carolina Roleplay | Whitelisted Regulations"),
    ))
    return view


AVORA_URL = "https://avorabot.online/panel/76dd6f88-57c1-4162-8656-da75b409f13f"
AVORA_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-avora.webp"
CMPD_GUILD = 1582210213019131966
CMPD_AVORA_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/cmpd-avora.png"
AVORA_DEPARTMENT_GUILDS = {
    1582198931205390358,  # North Carolina Highway Patrol
    1582206046770958488,  # Mecklenburg County Sheriff's Office
    1582210213019131966,  # Charlotte Mecklenburg Police Department
    1572470914786926602,  # Charlotte Fire & Rescue
    1572470237398573170,  # NC Department of Transportation
}


class AvoraPanel(discord.ui.LayoutView):
    def __init__(self, guild_id=None):
        super().__init__(timeout=None)
        banner = CMPD_AVORA_BANNER if guild_id == CMPD_GUILD else AVORA_BANNER
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(banner, description="Carolina Roleplay Avora")),
            discord.ui.Separator(),
            discord.ui.TextDisplay(
                "> Avora is the CAD system for Carolina Roleplay. Use it to coordinate "
                "communications, incidents, and department operations in ER:LC. "
                "Follow your department's procedures when using the system."
            ),
            discord.ui.Separator(),
            discord.ui.ActionRow(
                discord.ui.Button(label="Join Avora", url=AVORA_URL),
                discord.ui.Button(label="Department Website", url="https://avorabot.online/carolina#department"),
            ),
            discord.ui.Separator(),
            discord.ui.TextDisplay("-# Carolina Roleplay | Avora"),
        ))


async def refresh_legacy_community_panels(guild):
    # Update existing bot-authored community panels without disturbing ticket or dashboard controls.
    panel_footers = {
        "-# Wisconsin State Roleplay | Department Links": departments_panel,
        "-# Carolina Roleplay | Department Links": departments_panel,
        "-# Wisconsin State Roleplay | Boutique": boutique_panel,
        "-# Carolina Roleplay | Boutique": boutique_panel,
        "-# Wisconsin State Roleplay | Whitelisted Regulations": whitelisted_panel,
        "-# Carolina Roleplay | Whitelisted Regulations": whitelisted_panel,
        "-# Carolina Roleplay | Avora": lambda: AvoraPanel(guild.id),
    }
    if guild.id == CMPD_GUILD:
        panel_footers = {"-# Carolina Roleplay | Avora": lambda: AvoraPanel(guild.id)}
    for channel in guild.text_channels:
        if (channel.topic or "").startswith("wsrp-ticket/"):
            continue
        permissions = channel.permissions_for(guild.me)
        if not permissions.view_channel or not permissions.read_message_history:
            continue
        try:
            async for post in channel.history(limit=100):
                if post.author.id != guild.me.id or not post.components:
                    continue
                view = discord.ui.LayoutView.from_message(post, timeout=None)
                footer = next((item.content for item in view.walk_children()
                               if isinstance(item, discord.ui.TextDisplay) and item.content in panel_footers), None)
                if footer:
                    await post.edit(view=panel_footers[footer](), attachments=[], allowed_mentions=NO_PINGS)
        except (discord.HTTPException, ValueError):
            log.exception("Could not refresh community panels in channel %s", channel.id)


async def repost_channel_photo(message):
    """Post a formatted copy of supported image attachments."""
    if not message.attachments or len(message.attachments) > 10:
        return
    images = []
    for attachment in message.attachments:
        suffix = Path(attachment.filename).suffix.lower()
        if (not (attachment.content_type or "").lower().startswith("image/")
                or suffix not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}):
            return
        images.append((attachment, suffix))
    member = message.guild.me
    if member is None:
        return
    permissions = message.channel.permissions_for(member)
    if not (permissions.send_messages and permissions.attach_files):
        logging.getLogger("discord.client").warning(
            "Photo channel requires Send Messages and Attach Files")
        return
    files = []
    try:
        gallery_items = []
        for index, (attachment, suffix) in enumerate(images):
            filename = f"photo-{index + 1}{suffix}"
            file = await attachment.to_file(filename=filename, use_cached=True, spoiler=attachment.is_spoiler())
            files.append(file)
            gallery_items.append(discord.MediaGalleryItem(
                "attachment://" + file.filename, description=attachment.description,
                spoiler=attachment.is_spoiler()))
        contents = f"📎 | {message.author.mention}"
        if message.content:
            contents += "\n" + message.content
        view = discord.ui.LayoutView(timeout=None)
        view.add_item(discord.ui.Container(
            discord.ui.TextDisplay(contents),
            discord.ui.Separator(),
            discord.ui.MediaGallery(*gallery_items),
        ))
        await message.channel.send(view=view, files=files, allowed_mentions=NO_PINGS)
    except (discord.HTTPException, OSError, ValueError):
        log.exception("Could not repost a photo in channel %s", message.channel.id)
        return
    finally:
        for file in files:
            file.close()
    # Do not remove a user's photo unless every attachment was reposted.
    if not getattr(message, "stickers", None):
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException:
            log.exception("Could not delete the original photo in channel %s", message.channel.id)


async def dashboard_channel(guild):
    channel = guild.get_channel_or_thread(DASHBOARD_CHANNEL)
    if channel is None:
        try:
            channel = await guild.fetch_channel(DASHBOARD_CHANNEL)
        except discord.HTTPException:
            log.exception("Could not fetch dashboard channel %s", DASHBOARD_CHANNEL)
            return None
    if not isinstance(channel, (discord.abc.Messageable, discord.ForumChannel)):
        log.error("Dashboard destination %s is not messageable (type %s)", DASHBOARD_CHANNEL, type(channel).__name__)
        return None
    return channel


async def publish_dashboard(channel, bot_id):
    if isinstance(channel, discord.ForumChannel):
        threads = list(channel.threads)
        async for thread in channel.archived_threads(limit=100):
            threads.append(thread)
        thread = next((item for item in threads if item.name == "Game Regulations Dashboard"), None)
        if thread is None:
            thread, post = await channel.create_thread(
                name="Game Regulations Dashboard",
                view=Dashboard(),
                allowed_mentions=NO_PINGS,
                auto_archive_duration=10080,
            )
            log.info("Created dashboard forum post %s in thread %s", post.id, thread.id)
            return post
        if thread.archived:
            await thread.edit(archived=False)
        return await publish_dashboard(thread, bot_id)

    markers = ("WSRP Game Dashboard v1", "WSRP Community Dashboard", "Carolina Roleplay Community Dashboard")
    dashboard_posts = []
    async for post in channel.history(limit=100):
        if post.author.id != bot_id or not post.components:
            continue
        try:
            view = discord.ui.LayoutView.from_message(post, timeout=None)
        except (discord.HTTPException, ValueError):
            continue
        if any(
            isinstance(item, discord.ui.TextDisplay)
            and any(marker in item.content for marker in markers)
            for item in view.walk_children()
        ):
            dashboard_posts.append(post)

    if dashboard_posts:
        current = dashboard_posts[0]
        await current.edit(view=Dashboard(), allowed_mentions=NO_PINGS)
        for duplicate in dashboard_posts[1:]:
            try:
                await duplicate.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.exception("Could not delete duplicate dashboard post %s", duplicate.id)
        log.info("Updated dashboard post %s and removed %s duplicate(s) in channel %s",
                 current.id, len(dashboard_posts) - 1, channel.id)
        return current

    post = await channel.send(view=Dashboard(), allowed_mentions=NO_PINGS)
    log.info("Sent dashboard post %s in channel %s", post.id, channel.id)
    return post

class Assistance(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        card = discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Assistance")),
            discord.ui.Separator(),
            discord.ui.TextDisplay("**How can we assist you?**\nChoose the team that handles your request. The button beside each team opens a private ticket form."),
        )
        for key in ("general", "management"):
            name, _, description = TEAMS[key]
            card.add_item(discord.ui.Section(discord.ui.TextDisplay(f"**{name}**\n{description}"),
                                             accessory=SupportButton(key)))
            if key == "general":
                card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay("-# A transcript is saved when your ticket closes. Staff may review it for moderation and support quality."))
        self.add_item(card)


def panel_version(message):
    def buttons(components):
        for component in components:
            if isinstance(component, dict):
                yield component.get("custom_id", "")
                yield from buttons(component.get("components", []))
                yield from buttons([component.get("accessory")])
    ids = set(buttons([component.to_dict() for component in message.components]))
    if BUTTON_PREFIX + "general" in ids:
        return 2
    return 1 if MENU_ID in ids else 0


async def refresh_panel(message):
    await deliver_panel(message, view=Assistance(), allowed_mentions=NO_PINGS)
    logging.getLogger("discord.client").info("WSRP assistance panel refreshed in channel %s", message.channel.id)


class LegacyAssistance(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        menu = discord.ui.Select(custom_id=MENU_ID, options=[discord.SelectOption(label=TEAMS[key][0], value=key)
                                 for key in ("general", "management")])
        async def select(interaction):
            key = interaction.data["values"][0]
            if interaction.guild_id == GUILD and key in TEAMS:
                if key == "ownership":
                    await interaction.response.send_message(
                        "Board of Directors support is available through ticket escalation.", ephemeral=True)
                    return
                await interaction.response.send_modal(Request(key))
                await refresh_panel(interaction.message)
        menu.callback = select
        self.add_item(menu)


async def find_panel(channel, bot_id):
    async for message in channel.history(limit=100):
        if message.author.id == bot_id and panel_version(message):
            return message


class Request(discord.ui.Modal):
    details = discord.ui.TextInput(label="How can we help?", style=discord.TextStyle.paragraph,
                                  placeholder="Describe what happened and what you need help with.", max_length=1800)

    def __init__(self, key):
        self.key = key
        super().__init__(title=TEAMS[key][0])

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            profile = await dock_account_summary(interaction.user)
            view = SupportDetection(interaction.user, self.key, str(self.details).strip(), profile)
            await interaction.edit_original_response(content=None, view=view, allowed_mentions=NO_PINGS)
        except (discord.HTTPException, ValueError):
            log.exception("Could not prepare support detection for %s", interaction.user.id)
            await interaction.followup.send(
                "I couldn't prepare the ticket confirmation. Please try again or contact staff.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )


async def dock_account_summary(member):
    try:
        profile = await records.account(member)
    except (discord.HTTPException, VerificationError):
        log.exception("Could not read Dock verification record for %s", member.id)
        return "Verification details are temporarily unavailable."
    if not profile:
        return "No Dock-verified Roblox account is linked."
    account_id = str(profile["id"])
    username = discord.utils.escape_markdown(str(profile.get("name", "Roblox account")))
    display_name = discord.utils.escape_markdown(str(profile.get("displayName", "")))
    summary = f"[{username}](https://www.roblox.com/users/{account_id}/profile) ({account_id})"
    if display_name and display_name != username:
        summary += f" · Display name: {display_name}"
    return summary


class SupportDetection(discord.ui.LayoutView):
    def __init__(self, member, key, reason, profile):
        super().__init__(timeout=600)
        self.member_id = member.id
        self.key = key
        self.reason = reason
        self.busy = False
        team_name = TEAMS[key][0]
        safe_reason = discord.utils.escape_mentions(discord.utils.escape_markdown(reason))
        text = (
            f"### Support Detection: {team_name}\n"
            f"Greetings, {member.mention}. Our support service matched your request to **{team_name}**. "
            "Review the details below, then continue if they are correct.\n\n"
            "### User Information\n"
            f"- **Discord User:** {member.mention} ({member.id})\n"
            f"- **Roblox User:** {profile}\n"
            f"- **Ticket Reason:** {safe_reason}"
        )
        create = discord.ui.Button(label="Create Ticket", style=discord.ButtonStyle.primary)
        create.callback = self.create_ticket
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(text),
            discord.ui.Separator(),
            discord.ui.ActionRow(create),
        ))

    async def create_ticket(self, interaction):
        if interaction.user.id != self.member_id:
            return await interaction.response.send_message(
                "This ticket confirmation belongs to another member.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
        if self.busy:
            return await interaction.response.send_message(
                "Your ticket is already being opened.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
        self.busy = True
        await interaction.response.defer(ephemeral=True, thinking=True)
        await open_ticket(interaction, self.key, self.reason)


async def open_ticket(interaction, key, request):
    if key == "ownership":
        await interaction.followup.send("Board of Directors support is available through ticket escalation.",
                                        ephemeral=True, allowed_mentions=NO_PINGS)
        return
    guild = interaction.guild
    name, role_id, _ = TEAMS[key]
    marker = f"wsrp-ticket/{interaction.user.id}/{key}"
    if marker in opening:
        await interaction.followup.send("Your ticket is being opened.", ephemeral=True, allowed_mentions=NO_PINGS)
        return
    opening.add(marker)
    try:
        # Use cached text channels; fetching all channels fails on newer Discord channel types.
        existing = next((channel for channel in guild.text_channels if channel.topic == marker), None)
        if existing:
            await interaction.followup.send(
                f"Continue in your open ticket: {existing.mention}",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
            return
        target = guild.get_channel(DESTINATION)
        role = guild.get_role(role_id)
        if not isinstance(target, (discord.CategoryChannel, discord.TextChannel)) or role is None:
            await interaction.followup.send(
                "The ticket destination or support role is unavailable. Please contact staff.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
            return
        access = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True,
        )
        if guild.me is None:
            await interaction.followup.send(
                "I couldn't identify the bot's server member. Please contact staff.",
                ephemeral=True,
                allowed_mentions=NO_PINGS,
            )
            return
        channel = await guild.create_text_channel(
            f"{key}-{interaction.user.id}",
            category=target if isinstance(target, discord.CategoryChannel) else target.category,
            topic=marker,
            overwrites={
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                guild.me: access,
                interaction.user: access,
                role: access,
            },
            reason=f"{name} request",
        )
        try:
            card = await ticket_card(interaction.user, name, role, request)
            await deliver_panel(
                channel,
                view=card,
                allowed_mentions=discord.AllowedMentions(roles=[role], users=False, everyone=False),
            )
        except discord.HTTPException:
            await channel.delete(reason="Could not initialize ticket")
            raise
        await interaction.followup.send(
            f"Your {name} ticket is ready: {channel.mention}",
            ephemeral=True,
            allowed_mentions=NO_PINGS,
        )
        if isinstance(target, discord.TextChannel):
            try:
                await target.send(
                    f"**{name}** ticket opened · {channel.mention}",
                    allowed_mentions=NO_PINGS,
                )
            except discord.HTTPException:
                log.exception("Could not post ticket link for %s", channel.id)
    except discord.HTTPException:
        log.exception("Ticket creation failed")
        await interaction.followup.send(
            "Discord could not finish opening your ticket. Please try again or contact staff.",
            ephemeral=True,
            allowed_mentions=NO_PINGS,
        )
    except Exception:
        log.exception("Unexpected error while opening ticket for %s", interaction.user.id)
        await interaction.followup.send(
            "I hit an unexpected error while opening your ticket. Staff have been notified.",
            ephemeral=True,
            allowed_mentions=NO_PINGS,
        )
    finally:
        opening.discard(marker)



def ticket_team(interaction):
    channel = interaction.channel
    if interaction.guild_id == GUILD and isinstance(channel, discord.TextChannel):
        parts = (channel.topic or "").split("/")
        if len(parts) == 3 and parts[0] == "wsrp-ticket" and parts[1].isdigit():
            return TEAMS.get(parts[2])


async def ticket_card(member, team, role, request):
    profile_text = "No verified Roblox account is linked to this Discord member."
    try:
        profile = await records.account(member)
        if profile:
            try:
                profile = await roblox("GET", f"/v1/users/{profile['id']}")
            except VerificationError:
                pass  # The verified identity snapshot is available while Roblox is offline.
            joined = int(datetime.fromisoformat(profile["created"].replace("Z", "+00:00")).timestamp())
            username = discord.utils.escape_markdown(profile["name"])
            display = discord.utils.escape_markdown(profile["displayName"])
            profile_text = (f"**Username**  [{username}](https://www.roblox.com/users/{profile['id']}/profile)\n"
                            f"**Display name**  {display}\n**Roblox ID**  `{profile['id']}`\n"
                            f"**Account created**  <t:{joined}:D> (<t:{joined}:R>)")
            about = re.sub(r"WSRP-[a-fA-F0-9]{24}", "", profile.get("description", "")).strip()
            if about:
                profile_text += "\n**About**  " + discord.utils.escape_markdown(about[:350])
    except (discord.HTTPException, VerificationError):
        log.exception("Could not read verification record for %s", member.id)
        profile_text = "The verification record is temporarily unavailable."
    return render_ticket(member.id, next(key for key, value in TEAMS.items() if value[1] == role.id),
                         profile_text, discord.utils.escape_markdown(request), guild=member.guild)


LEVELS = tuple(TEAMS)
mutating_tickets = set()


def ticket_state(channel):
    parts = (getattr(channel, "topic", "") or "").split("/")
    if len(parts) == 3 and parts[0] == "wsrp-ticket" and parts[1].isdigit() and parts[2] in TEAMS:
        return int(parts[1]), parts[2]


async def rename_ticket(message):
    channel = message.channel
    state = ticket_state(channel)
    staff_roles = STAFF_COMMAND_ROLES | {team[1] for team in TEAMS.values()}
    if not is_staff(message.author, staff_roles):
        return
    if not state or not isinstance(channel, discord.TextChannel):
        await channel.send("Use `$rename <new name>` inside an open ticket.", allowed_mentions=NO_PINGS, delete_after=15)
        return
    parts = message.content.strip().split(None, 1)
    new_name = re.sub(r"\s+", "-", parts[1].strip().lower()) if len(parts) == 2 else ""
    if not new_name or len(new_name) > 100 or not re.fullmatch(r"[\w-]+", new_name):
        await channel.send("Use `$rename <new name>` with letters, numbers, spaces, hyphens or underscores (up to 100 characters).",
                           allowed_mentions=NO_PINGS, delete_after=15)
        return
    if not channel.permissions_for(message.guild.me).manage_channels:
        await channel.send("I need Manage Channels permission in this ticket to rename it.", allowed_mentions=NO_PINGS, delete_after=15)
        return
    try:
        await channel.edit(name=new_name, reason=f"Ticket renamed by {message.author.id}")
        await channel.send(f"Ticket renamed to **{discord.utils.escape_markdown(new_name)}**.",
                           allowed_mentions=NO_PINGS, delete_after=15)
    except discord.Forbidden:
        await channel.send("Discord denied the rename. Please check my Manage Channels permission.", allowed_mentions=NO_PINGS, delete_after=15)
    except discord.HTTPException:
        await channel.send("Discord couldn't rename this ticket. Please try again later.", allowed_mentions=NO_PINGS, delete_after=15)


def destination_team(key, step):
    index = LEVELS.index(key) + step
    return LEVELS[index] if 0 <= index < len(LEVELS) else None


def online_staff_summary(guild, role_id):
    if not PRESENCE_INTENT_ENABLED:
        return "### Online staff\nLive staff availability is unavailable right now."
    role = guild.get_role(role_id) if guild else None
    if role is None:
        return "### Online staff\nThe assigned team is unavailable."
    online = sorted(
        (member for member in role.members
         if member.status in (discord.Status.online, discord.Status.idle, discord.Status.dnd)),
        key=lambda member: member.display_name.casefold(),
    )
    if not online:
        return "### Online staff\nNo assigned team members are online right now."
    return "### Online staff\n" + ", ".join(member.mention for member in online)


def render_ticket(opener, key, profile, request, claimant=None, guild=None):
    team, role_id, _ = TEAMS[key]
    view = discord.ui.LayoutView(timeout=None)
    controls = TicketControls()
    buttons = {item.label: item for item in controls.children}
    buttons["Claim"].disabled = claimant is not None
    buttons["Escalate"].disabled = destination_team(key, 1) is None
    buttons["De-escalate"].disabled = destination_team(key, -1) is None
    assignment = f"## {team}\nOpened by <@{opener}> · Assigned to <@&{role_id}>"
    assignment += f"\n**Claimed by** <@{claimant}>" if claimant else "\n**Status** · Awaiting claim"
    view.add_item(discord.ui.Container(
        discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Assistance")),
        discord.ui.TextDisplay(assignment),
        discord.ui.Separator(),
        discord.ui.TextDisplay("### Roblox account\n" + profile),
        discord.ui.TextDisplay(online_staff_summary(guild, role_id)),
        discord.ui.TextDisplay("### Support request\n" + request),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Transfers move this conversation to the next team and release the current claim."),
        discord.ui.ActionRow(*controls.children),
    ))
    return view


def read_card(message):
    texts, ids = [], set()
    for component in message.components:
        data = component.to_dict()
        for item in data.get("components", []):
            if item.get("type") == 10:
                texts.append(item["content"])
            for button in item.get("components", []):
                ids.add(button.get("custom_id"))
        ids.update(button.get("custom_id") for button in data.get("components", []))
    if "wsrp:ticket:close:v1" not in ids:
        return None
    profile = next((s.removeprefix("### Roblox account\n") for s in texts if s.startswith("### Roblox account\n")), None)
    request = next((s.removeprefix("### Support request\n") for s in texts if s.startswith("### Support request\n")), None)
    if request is None and message.embeds:
        request = discord.utils.escape_markdown(message.embeds[0].description or "")
    if request is None:
        return None
    header = next((s for s in texts if s.startswith("## ")), "")
    claim = re.search(r"\n\*\*Claimed by\*\* <@(\d+)>", header)
    return (profile or "No Roblox details were recorded when this ticket opened.", request,
            int(claim[1]) if claim else None, header.split("\n")[0], "wsrp:ticket:claim:v1" in ids)


async def save_card(message, opener, key, profile, request, claimant):
    await deliver_panel(message, content=None, embeds=[], view=render_ticket(opener, key, profile, request, claimant, guild=message.guild),
                       allowed_mentions=NO_PINGS)


async def migrate_ticket_access(channel):
    state = ticket_state(channel)
    if not state or state[1] not in ("management", "ownership"):
        return False
    key = state[1]
    role = channel.guild.get_role(TEAMS[key][1])
    if role is None:
        raise ValueError(f"Ticket support role {TEAMS[key][1]} is missing")
    overwrites = channel.overwrites
    changed = False
    for target in list(overwrites):
        if target.id in LEGACY_TICKET_ROLES:
            del overwrites[target]
            changed = True
    existing = overwrites.get(role)
    if existing is None or any(getattr(existing, permission) is not True
                               for permission in ("view_channel", "send_messages", "read_message_history", "attach_files")):
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                       read_message_history=True, attach_files=True)
        changed = True
    if changed:
        await channel.edit(overwrites=overwrites, reason="Update ticket support team access")
    return changed


async def upgrade_ticket(channel, bot_id, refresh_availability=False):
    access_changed = await migrate_ticket_access(channel)
    # The opening card is normally the first message. Earlier conversations retain their original request.
    async for message in channel.history(limit=12, oldest_first=True):
        if message.author.id != bot_id:
            continue
        card = read_card(message)
        if card:
            current = await channel.guild.fetch_channel(channel.id)
            state = ticket_state(current)
            if not state:
                break
            opener, key = state
            status_text = next(
                (item.get("content") for component in message.components
                 for item in component.to_dict().get("components", [])
                 if item.get("type") == 10 and item.get("content", "").startswith("### Online staff\n")),
                None,
            )
            status_changed = refresh_availability and status_text != online_staff_summary(channel.guild, TEAMS[key][1])
            if access_changed or status_changed or not card[4] or card[3] != "## " + TEAMS[key][0] or not any(
                f.filename == "wsrp-" + BANNER.split("/")[-2] + ".png" for f in message.attachments
            ):
                await save_card(message, opener, key, card[0], card[1], None if access_changed else card[2])
                logging.getLogger("discord.client").info("Updated open WSRP ticket %s", channel.id)
            break


async def manage_ticket(interaction, action):
    cid = interaction.channel_id
    if cid in mutating_tickets or cid in closing:
        return await interaction.response.send_message("Another ticket action is in progress.", ephemeral=True)
    mutating_tickets.add(cid)
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
        channel = await interaction.guild.fetch_channel(cid)
        state = ticket_state(channel)
        if not state or interaction.guild_id != GUILD or not is_staff(interaction.user, {TEAMS[state[1]][1]}):
            return await interaction.followup.send("Only the assigned team can manage this ticket.", ephemeral=True)
        opener, key = state
        message = await channel.fetch_message(interaction.message.id)
        card = read_card(message)
        if not card:
            return await interaction.followup.send("The opening ticket card could not be read.", ephemeral=True)
        profile, request, claimant, heading, _ = card
        if heading != "## " + TEAMS[key][0]:
            await save_card(message, opener, key, profile, request, None)
            return await interaction.followup.send("The ticket card has been refreshed. Select the action again.", ephemeral=True)
        if action == "claim":
            if claimant:
                return await interaction.followup.send(f"This ticket is already claimed by <@{claimant}>.", ephemeral=True)
            await save_card(message, opener, key, profile, request, interaction.user.id)
            return await interaction.followup.send("You claimed this ticket.", ephemeral=True)
        destination = destination_team(key, 1 if action == "up" else -1)
        if destination is None:
            return await interaction.followup.send("This ticket is already at the end of that support path.", ephemeral=True)
        team, role_id, _ = TEAMS[destination]
        role = channel.guild.get_role(role_id)
        if role is None:
            return await interaction.followup.send("The destination team role is missing.", ephemeral=True)
        overwrites = channel.overwrites
        team_roles = LEGACY_TICKET_ROLES | {value[1] for value in TEAMS.values()}
        for target in list(overwrites):
            if target.id in team_roles:
                del overwrites[target]
        overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                       read_message_history=True, attach_files=True)
        await channel.edit(overwrites=overwrites, topic=f"wsrp-ticket/{opener}/{destination}",
                           reason=f"Ticket transferred by {interaction.user.id} to {team}")
        await save_card(message, opener, destination, profile, request, None)
        await channel.send(f"{role.mention} · {interaction.user.mention} transferred this ticket from **{TEAMS[key][0]}** to **{team}**.",
                           allowed_mentions=discord.AllowedMentions(roles=[role], users=False, everyone=False))
        await interaction.followup.send(f"Transferred to {team}.", ephemeral=True)
    except discord.HTTPException:
        log.exception("Ticket action failed for %s", cid)
        await interaction.followup.send("Discord could not complete every step. Check the current assignment before retrying.", ephemeral=True)
    finally:
        mutating_tickets.discard(cid)


async def archive(channel, destination, closer):
    # JSON lines keep message boundaries, multiline content, and attachment metadata intact.
    buffer = bytearray()
    part = 1
    async def upload():
        await destination.send(f"**Ticket transcript** · {channel.name} · Part {part}",
                               file=discord.File(io.BytesIO(buffer), filename=f"ticket-{channel.id}-{part}.jsonl"),
                               allowed_mentions=NO_PINGS)
    def line(record):
        return (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    buffer.extend(line(dict(ticket=channel.id, topic=channel.topic, closed_by=closer.id)))
    async for msg in channel.history(limit=None, oldest_first=True):
        record = line(dict(id=msg.id, time=msg.created_at.isoformat(), author=str(msg.author), author_id=msg.author.id,
                           text=msg.content, components=[component.to_dict() for component in msg.components], embeds=[e.to_dict() for e in msg.embeds],
                           attachments=[dict(name=a.filename, url=a.url) for a in msg.attachments]))
        if len(buffer) + len(record) > 7_000_000:
            await upload()
            buffer.clear()
            part += 1
        buffer.extend(record)
    await upload()


class TicketControls(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.success, custom_id="wsrp:ticket:claim:v1")
    async def claim(self, interaction, button):
        await manage_ticket(interaction, "claim")

    @discord.ui.button(label="De-escalate", style=discord.ButtonStyle.secondary, custom_id="wsrp:ticket:down:v1")
    async def down(self, interaction, button):
        await manage_ticket(interaction, "down")

    @discord.ui.button(label="Escalate", style=discord.ButtonStyle.primary, custom_id="wsrp:ticket:up:v1")
    async def up(self, interaction, button):
        await manage_ticket(interaction, "up")

    @discord.ui.button(label="Close ticket", style=discord.ButtonStyle.danger, custom_id="wsrp:ticket:close:v1")
    async def close_ticket(self, interaction, button):
        team = ticket_team(interaction)
        if not team or not is_staff(interaction.user, {team[1]}):
            await interaction.response.send_message("Only the assigned team can close this ticket.", ephemeral=True)
            return
        view = discord.ui.View(timeout=60)
        confirm = discord.ui.Button(label="Save transcript and close", style=discord.ButtonStyle.danger)
        async def finish(click):
            team = ticket_team(click)
            if not team or not is_staff(click.user, {team[1]}) or click.user.id != interaction.user.id:
                await click.response.send_message("Only the staff member who requested closure can confirm.", ephemeral=True)
                return
            if click.channel_id in closing or click.channel_id in mutating_tickets:
                await click.response.send_message("This ticket is already closing.", ephemeral=True)
                return
            closing.add(click.channel_id)
            try:
                await click.response.edit_message(content="Saving the transcript.", view=None)
                current = await click.guild.fetch_channel(click.channel_id)
                state = ticket_state(current)
                if not state or not is_staff(click.user, {TEAMS[state[1]][1]}):
                    await click.followup.send("The ticket assignment changed. The current team must close it.", ephemeral=True)
                    return
                destination = click.guild.get_channel(TRANSCRIPTS)
                if not isinstance(destination, discord.TextChannel):
                    await click.followup.send("The transcript channel is unavailable. The ticket is still open.", ephemeral=True)
                    return
                await archive(click.channel, destination, click.user)
                await click.channel.delete(reason=f"Resolved by {click.user}")
            except discord.HTTPException:
                log.exception("Ticket closure failed for %s", click.channel_id)
                await click.followup.send("Discord could not finish closing this ticket. Check the transcript channel before retrying.", ephemeral=True)
            finally:
                closing.discard(click.channel_id)
        confirm.callback = finish
        view.add_item(confirm)
        await interaction.response.send_message("Save the conversation and delete this ticket channel?", view=view, ephemeral=True)


STAFF_SLASH_ROLES = {1583264037368635492, 1583264042871427113, 1583264042707853473, 1583264047816507462}


class StaffCommandTree(discord.app_commands.CommandTree):
    async def interaction_check(self, interaction):
        if (interaction.guild_id != onboarding.STAFF_GUILD
                or (interaction.data or {}).get("type", 1) != 1):
            return True
        if any(role.id in STAFF_SLASH_ROLES for role in getattr(interaction.user, "roles", ())):
            return True
        if interaction.type == discord.InteractionType.autocomplete:
            await interaction.response.autocomplete([])
        else:
            await interaction.response.send_message(
                "Only the designated staff roles can use slash commands in this server.", ephemeral=True)
        return False


class WSRP(discord.Client):
    health_runner = None
    checked_assistance = False

    def dispatch(self, event, /, *args, **kwargs):
        super().dispatch(event, *args, **kwargs)
        logger = getattr(self, "server_logger", None)
        if logger is not None:
            logger.capture(event, *args)

    def schedule_staff_refresh(self):
        if not PRESENCE_INTENT_ENABLED:
            return
        self.staff_refresh_pending = True
        task = getattr(self, "staff_refresh_task", None)
        if not task or task.done():
            self.staff_refresh_task = asyncio.create_task(self.refresh_online_staff())

    async def refresh_online_staff(self):
        while getattr(self, "staff_refresh_pending", False) and not self.is_closed():
            self.staff_refresh_pending = False
            await asyncio.sleep(10)
            guild = self.get_guild(GUILD)
            if guild is None:
                return
            for channel in list(guild.text_channels):
                if not ticket_state(channel):
                    continue
                if channel.id in mutating_tickets or channel.id in closing:
                    self.staff_refresh_pending = True
                    continue
                mutating_tickets.add(channel.id)
                try:
                    await upgrade_ticket(channel, self.user.id, refresh_availability=True)
                except (discord.HTTPException, ValueError):
                    log.exception("Could not refresh staff availability for ticket %s", channel.id)
                finally:
                    mutating_tickets.discard(channel.id)
                await asyncio.sleep(1)

    async def on_presence_update(self, before, after):
        if after.guild.id != GUILD or before.status == after.status:
            return
        team_ids = {team[1] for team in TEAMS.values()}
        if any(role.id in team_ids for role in after.roles):
            self.schedule_staff_refresh()

    async def on_member_update(self, before, after):
        if after.guild.id != GUILD:
            return
        team_ids = {team[1] for team in TEAMS.values()}
        before_teams = {role.id for role in before.roles} & team_ids
        after_teams = {role.id for role in after.roles} & team_ids
        if before_teams != after_teams:
            self.schedule_staff_refresh()

    async def health(self, request):
        ready = self.is_ready() and self.get_guild(GUILD) is not None
        return web.Response(text="ready\n" if ready else "unavailable\n", status=200 if ready else 503)

    async def on_ready(self):
        guild = self.get_guild(GUILD)
        if guild and not getattr(self, "voice_overflow_checked", False):
            self.voice_overflow_checked = True
            asyncio.create_task(self.voice_overflow.reconcile(guild))
        if not getattr(self, "cmpd_avora_checked", False):
            cmpd = self.get_guild(CMPD_GUILD)
            if cmpd:
                self.cmpd_avora_checked = True
                asyncio.create_task(refresh_legacy_community_panels(cmpd))
        if guild is None:
            log.warning("Discord connected, but the bot cannot see WSRP guild %s", GUILD)
        else:
            logging.getLogger("discord.client").info("WSRP ready in guild %s", guild.id)
            if guild.me.display_name.lower().startswith("wsrp"):
                try:
                    await guild.me.edit(nick="Carolina Roleplay", reason="Update community branding")
                except discord.HTTPException:
                    log.warning("Could not update the bot nickname in guild %s", guild.id)
        if os.getenv("RENDER") and self.health_runner is None:
            app = web.Application()
            app.router.add_get("/healthz", self.health)
            runner = web.AppRunner(app, access_log=None)
            await runner.setup()
            try:
                await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000"))).start()
            except Exception:
                await runner.cleanup()
                raise
            self.health_runner = runner

        if guild and not self.checked_assistance:
            asyncio.create_task(reconcile_session_voice(guild))
            self.schedule_staff_refresh()
            self.checked_assistance = True
            asyncio.create_task(refresh_legacy_community_panels(guild))
            try:
                await refresh_verification_banner(guild)
            except (discord.HTTPException, VerificationError):
                log.exception("Could not refresh verification banner")
            for channel in guild.text_channels:
                if ticket_state(channel):
                    try:
                        await upgrade_ticket(channel, self.user.id)
                    except (discord.HTTPException, ValueError):
                        log.exception("Could not update ticket controls for %s", channel.id)
                    continue
                if (channel.id != 1579408792754323456 and not any(word in channel.name.lower() for word in ("assist", "support"))) or (channel.topic or "").startswith("wsrp-ticket/"):
                    continue
                try:
                    existing = await find_panel(channel, self.user.id)
                    if existing:
                        await refresh_panel(existing)
                    elif channel.id == 1579408792754323456:
                        post = await deliver_panel(channel, view=Assistance(), nonce="wsrp-assistance-recover",
                                                   allowed_mentions=NO_PINGS)
                        log.warning("Restored Assistance post %s with attachments %s", post.id,
                                    [file.filename for file in post.attachments])
                except discord.Forbidden:
                    continue
                except discord.HTTPException:
                    log.exception("Could not refresh assistance channel %s", channel.id)
            destination = await dashboard_channel(guild)
            if destination:
                try:
                    await publish_dashboard(destination, self.user.id)
                except (discord.HTTPException, ValueError):
                    log.exception("Could not publish dashboard in channel %s", DASHBOARD_CHANNEL)

    async def update_sessions(self):
        await self.wait_until_ready()
        guild = self.get_guild(GUILD)
        if guild:
            hub = guild.get_channel(SESSION_CHANNEL)
            if hub:
                try:
                    async for post in hub.history(limit=None):
                        if post.author.id != self.user.id or not post.components:
                            continue
                        view = discord.ui.LayoutView.from_message(post, timeout=None)
                        texts = [item for item in view.walk_children() if isinstance(item, discord.ui.TextDisplay)]
                        event, _ = session_event(post)
                        if event not in SESSION_ART:
                            continue
                        gallery = next((item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery)), None)
                        if gallery is None:
                            continue
                        notes = [item for item in texts if item.content.startswith(("Staff: ER:LC", "Staff: the ER:LC"))]
                        old_controller = any("🎮" in item.content for item in texts)
                        old_shutdown = event == "$ssd" and any("🚫 Session Shutdown" in item.content for item in texts)
                        containers = [item for item in view.walk_children() if isinstance(item, discord.ui.Container)]
                        has_accent = any(item.accent_colour is not None for item in containers)
                        asset = SESSION_ART[event]
                        filename = "wsrp-" + asset.split("/")[-2] + ".png"
                        if notes or old_controller or old_shutdown or has_accent or not any(file.filename == filename for file in post.attachments):
                            for item in notes:
                                item.parent.remove_item(item)
                            for item in texts:
                                item.content = item.content.replace("Wisconsin State Roleplay", "Carolina Roleplay").replace(
                                    "🎮", "<:pastelwhitegamecontroller:1584361529447551186>").replace(
                                    "🚫 Session Shutdown", "<:Offline:1586669562940620864> Session Shutdown")
                            for item in containers:
                                item.accent_colour = None
                            gallery.items = [discord.MediaGalleryItem(asset, description="Carolina Roleplay session announcement")]
                            view.stop()
                            await deliver_panel(post, view=view, allowed_mentions=NO_PINGS)
                except discord.HTTPException:
                    log.exception("Could not finish cleaning previous shutdown announcements")
            for channel in guild.text_channels:
                if channel.id == SESSION_CHANNEL or "session" in channel.name.lower():
                    try:
                        await sync_session(channel, self.user.id, command_id=SESSION_CHANNEL if channel.id == SESSION_CHANNEL else None)
                    except discord.HTTPException:
                        log.warning("Could not reconcile session panels in %s", channel.id)
        first = True
        while not self.is_closed():
            if first or tracked_sessions:
                data = await server_snapshot()
                if first:
                    log.warning("ER:LC session check: player count=%s, server name received=%s, join code received=%s",
                                data.get("CurrentPlayers"), bool(data.get("Name")), bool(data.get("JoinKey")))
                    first = False
                for post in list(tracked_sessions.values()):
                    try:
                        await sync_session(post.channel, self.user.id, after=discord.Object(id=post.id - 1))
                    except (discord.NotFound, discord.Forbidden):
                        tracked_sessions.pop(post.id, None)
                    except discord.HTTPException:
                        log.warning("Session panel update failed for %s", post.id)
            await asyncio.sleep(60)

    async def monitor_liveries(self):
        await self.wait_until_ready()
        monitor = LiveryMonitor()
        logging.getLogger("discord.client").info("Police and Sheriff livery monitoring started")
        logged_snapshot = False
        last_livery_diagnostic = None
        while not self.is_closed():
            try:
                data = await server_snapshot()
                if not logged_snapshot and "_livery_observed_at" in data:
                    logging.getLogger("discord.client").info(
                        "Livery monitor received ER:LC data: %s players, %s vehicles",
                        len(data["Players"]), len(data["Vehicles"]))
                    logged_snapshot = True
                if "_livery_observed_at" in data:
                    players, vehicles = data["Players"], data["Vehicles"]
                    names = {str(p.get("Player", "")).split(":")[0].casefold()
                             for p in players if isinstance(p, dict)}
                    teams = sorted({str(p.get("Team", "")) for p in players if isinstance(p, dict)})
                    details = sorted((str(v.get("Texture", "<missing>")),
                                      "matched" if str(v.get("Owner", "")).strip().casefold() in names else "unmatched",
                                      str(v.get("Name", "<missing>")))
                                     for v in vehicles if isinstance(v, dict))
                    diagnostic = (tuple(teams), tuple(details))
                    if diagnostic != last_livery_diagnostic:
                        logging.getLogger("discord.client").info("Livery diagnostic: teams=%s vehicles=%s", teams, details)
                        last_livery_diagnostic = diagnostic
                actions = monitor.observe(data)
                if actions:
                    player_id, name, action = actions[0]
                    command = (f":pm {name} Please put a livery on your vehicle."
                               if action == "message" else f":wanted {name}")
                    ok, delay = await send_livery_command(command)
                    monitor.complete(player_id, action, ok, time.monotonic() + delay)
                    if ok:
                        logging.getLogger("discord.client").info("Livery %s command accepted for player %s", action, player_id)
            except Exception:
                log.exception("ER:LC livery check failed")
                monitor.pending.clear()
                monitor.last_observation = None
            await asyncio.sleep(15)

    async def monitor_communications(self):
        await self.wait_until_ready()
        monitor = communications.CommunicationsMonitor()
        logging.getLogger("discord.client").info("ER:LC communications monitoring started for guild %s", GUILD)
        last_diagnostic = 0.0
        while not self.is_closed():
            try:
                guild = self.get_guild(GUILD)
                if not self.is_ready() or guild is None or guild.unavailable:
                    monitor.reset()
                else:
                    if not guild.chunked:
                        await asyncio.wait_for(guild.chunk(cache=True), timeout=10)
                    if not guild.chunked:
                        monitor.reset()
                    else:
                        data = await server_snapshot()
                        actions = monitor.observe(data, communications.voice_names(guild),
                                                  communications.exempt_names(guild))
                        if time.monotonic() - last_diagnostic >= 60:
                            players = data.get("Players")
                            logging.getLogger("discord.client").info(
                                "Communications monitor: players=%s pending=%s due=%s",
                                len(players) if isinstance(players, list) else "unavailable",
                                len(monitor.pending), len(actions))
                            last_diagnostic = time.monotonic()
                        for player_id, username, action in actions:
                            status = await communications.linked_status(guild, player_id)
                            now = time.monotonic()
                            if not self.is_ready() or guild.unavailable or not guild.chunked:
                                monitor.reset()
                                break
                            if now - data.get("_players_observed_at", 0) > communications.MAX_SAMPLE_GAP:
                                break
                            elif status is None:
                                monitor.complete(player_id, action, False, now, now + 60)
                                log.warning("Dock could not confirm communications exemption for player %s", player_id)
                            elif (status[0]
                                  or communications.in_voice(username, communications.voice_names(guild))
                                  or communications.in_voice(username, communications.exempt_names(guild))):
                                monitor.pending.pop(player_id, None)
                                logging.getLogger("discord.client").info(
                                    "Communications check skipped player %s: exempt or in voice", player_id)
                            else:
                                command = (f":pm {username} Please join voice chat. Code: crpnc. "
                                           "You have 5 minutes to join."
                                           if action == "warn" else f":jail {username}")
                                ok, delay = await send_livery_command(command)
                                completed_at = time.monotonic()
                                monitor.complete(player_id, action, ok, completed_at, completed_at + delay)
                                if ok:
                                    logging.getLogger("discord.client").info("Communications %s command accepted for player %s", action, player_id)
                                break
            except (discord.HTTPException, discord.ClientException, asyncio.TimeoutError):
                monitor.reset()
                log.warning("Communications check could not obtain reliable Discord voice data")
            except Exception:
                monitor.reset()
                log.exception("ER:LC communications check failed")
            await asyncio.sleep(15)

    async def close(self):
        if getattr(self, "priority_manager", None):
            await self.priority_manager.stop()
        if getattr(self, "dispatch_connection", None):
            await self.dispatch_connection.stop()
        if getattr(self, "server_logger", None):
            await self.server_logger.stop()
        if getattr(self, "poll_manager", None):
            await self.poll_manager.stop()
        if getattr(self, "giveaway_manager", None):
            await self.giveaway_manager.stop()
        if getattr(self, "livery_task", None):
            self.livery_task.cancel()
        if getattr(self, "communications_task", None):
            self.communications_task.cancel()
        if getattr(self, "staff_refresh_task", None):
            self.staff_refresh_task.cancel()
        if getattr(self, "session_task", None):
            self.session_task.cancel()
        if self.health_runner is not None:
            await self.health_runner.cleanup()
        await super().close()

    async def setup_hook(self):
        self.server_logger = server_logs.ServerLogger(self)
        self.server_logger.start()
        self.command_tree = StaffCommandTree(self)
        await membercount.register_global(self, self.command_tree, GUILD)
        await staff_commands.register(self, self.command_tree)
        await emergency_911.register(self, self.command_tree, faculty_voice_lock)
        self.dispatch_connection = emergency_911.DispatchConnection(self, faculty_voice_lock)
        self.dispatch_connection.start()
        self.poll_manager = polls.PollManager(self)
        self.poll_manager.start()
        self.giveaway_manager = giveaways.GiveawayManager(self)
        self.giveaway_manager.start()
        self.priority_manager = priority.PriorityManager(self, send_livery_command)
        self.priority_manager.start()
        self.voice_overflow = voice_overflow.OverflowManager()
        self.voice_overflow.start()
        self.livery_task = asyncio.create_task(self.monitor_liveries())
        self.communications_task = asyncio.create_task(self.monitor_communications())
        self.session_task = asyncio.create_task(self.update_sessions())
        session_controls = discord.ui.View(timeout=None)
        session_controls.add_item(CastSessionVote())
        session_controls.add_item(SessionRefresh())
        session_controls.add_item(SessionAlerts())
        self.add_view(session_controls)
        self.add_view(Assistance())
        legacy_ownership = discord.ui.View(timeout=None)
        legacy_ownership.add_item(SupportButton("ownership"))
        self.add_view(legacy_ownership)
        self.add_view(LegacyAssistance())
        self.add_view(VerificationPanel())
        self.add_view(Dashboard())
        self.add_view(BoutiquePanel())
        self.add_view(TicketControls())
        self.add_view(onboarding.OnboardingPanel())
        self.add_view(onboarding.AgreementView())
        self.add_view(career.CareerPanel())
        self.add_view(career.ReviewView())

    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return
        if message.guild.id == onboarding.STAFF_GUILD and message.content.strip().lower() == "$staffinfo":
            try:
                await message.channel.send(view=staff_info.panel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send staff information in channel %s", message.channel.id)
            finally:
                try:
                    await message.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.warning("Could not delete staff information command in channel %s", message.channel.id)
            return
        if message.guild.id == onboarding.STAFF_GUILD and message.content.strip().lower() == "$onboarding":
            try:
                await message.channel.send(embed=onboarding.panel_embed(), view=onboarding.OnboardingPanel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send onboarding panel in channel %s", message.channel.id)
            finally:
                try:
                    await message.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.warning("Could not delete onboarding command in channel %s", message.channel.id)
            return
        if message.guild.id != GUILD:
            command = message.content.strip().lower()
            name = command.split(None, 1)[0] if command else ""
            is_avora = message.guild.id in AVORA_DEPARTMENT_GUILDS and command == "$avora"
            is_doj_global_moderation = (message.guild.id == 1585166924092805133
                                        and name in global_moderation.GLOBAL_COMMANDS)
            if not (is_avora or is_doj_global_moderation):
                return
            try:
                await self.process_command(message)
            finally:
                try:
                    await message.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.warning("Could not delete command in channel %s", message.channel.id)
            return
        if message.channel.id == PHOTO_CHANNEL and message.attachments:
            await repost_channel_photo(message)
            return
        command = message.content.strip().lower()
        name = command.split(None, 1)[0] if command else ""
        recognized = (
            name in moderation.COMMANDS or name in global_moderation.GLOBAL_COMMANDS
            or name in SESSION_ART
            or name in {"$svv", "$verify", "$sessioninfo", "$assistance", "$department",
                        "$dashboard", "$boutique", "$whitelisted", "$career", "$poll", "$avora", "$giveaway", "$boost", "$rename", "!prio", "$prio"}
        )
        if not recognized:
            return
        try:
            await self.process_command(message)
        finally:
            try:
                await message.delete()
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.warning("Could not delete command in channel %s", message.channel.id)

    async def process_command(self, message):
        command = message.content.strip().lower()
        if command in ("!prio", "$prio"):
            if not is_staff(message.author, STAFF_COMMAND_ROLES | {team[1] for team in TEAMS.values()}):
                return
            if not self.priority_manager.available:
                await message.channel.send("Priority storage is unavailable. Please contact an administrator.", allowed_mentions=NO_PINGS, delete_after=20)
                return
            try:
                await self.priority_manager.publish(message.channel)
            except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                log.exception("Could not post the priority panel")
                await message.channel.send("I couldn't post the priority panel. Please check my permissions and banner availability.", allowed_mentions=NO_PINGS, delete_after=20)
            return
        if command.split(None, 1)[0] == "$rename":
            await rename_ticket(message)
            return
        if command == "$boost":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                destination = message.guild.get_channel(SESSION_CHANNEL)
                if destination is None:
                    destination = await message.guild.fetch_channel(SESSION_CHANNEL)
                data = await server_snapshot()
                roles = session_boost.roles_for(message.guild)
                await destination.send(
                    view=session_boost.panel(data.get("JoinKey"), message.author.id, roles),
                    allowed_mentions=discord.AllowedMentions(everyone=False, users=False, roles=roles),
                    nonce=message.id,
                )
            except (discord.HTTPException, OSError, ValueError):
                log.exception("Could not post the session boost panel")
                await message.channel.send("I couldn't post the session boost. Please check my permissions.",
                                           allowed_mentions=NO_PINGS, delete_after=30)
            return
        if command and command.split(None, 1)[0] == "$giveaway":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                seconds, count, prize = giveaways.parse_command(message.content)
                await self.giveaway_manager.create(message.channel, message.author.id, seconds, count, prize)
            except ValueError as exc:
                await message.channel.send(str(exc), delete_after=30, allowed_mentions=NO_PINGS)
            except (OSError, discord.HTTPException):
                log.exception("Could not publish giveaway in channel %s", message.channel.id)
                await message.channel.send("I couldn't create the giveaway. Check my permissions and storage.", delete_after=30, allowed_mentions=NO_PINGS)
            return
        if command == "$avora":
            if message.guild.id == GUILD:
                if not is_staff(message.author, STAFF_COMMAND_ROLES):
                    return
            else:
                permissions = message.author.guild_permissions
                if message.guild.id not in AVORA_DEPARTMENT_GUILDS or not (
                    permissions.administrator or permissions.manage_guild or permissions.manage_channels
                ):
                    return
            try:
                await message.channel.send(view=AvoraPanel(message.guild.id), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send Avora panel in channel %s", message.channel.id)
            return
        if command == "$poll":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            if self.poll_manager.storage_error:
                await message.channel.send("Polls are temporarily unavailable. Please ask an administrator to check the bot.", delete_after=30, allowed_mentions=NO_PINGS)
                return
            try:
                await message.channel.send(
                    embed=discord.Embed(title="Create a poll", description="Press the button to enter the poll question, answers, and duration."),
                    view=polls.CreatePollView(self.poll_manager, message.author.id, message.channel),
                    allowed_mentions=NO_PINGS, delete_after=600,
                )
            except discord.HTTPException:
                log.exception("Could not open poll form in channel %s", message.channel.id)
            return
        if command == "$career":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                await message.channel.send(view=career.CareerPanel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send career panel in channel %s", message.channel.id)
            return
        if command == "$whitelisted":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass
            try:
                await message.channel.send(view=whitelisted_panel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send whitelisted panel in channel %s", message.channel.id)
            return
        if command == "$boutique":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass
            try:
                await message.channel.send(view=boutique_panel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send boutique panel in channel %s", message.channel.id)
            return
        if command == "$department":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass
            try:
                await message.channel.send(view=departments_panel(), allowed_mentions=NO_PINGS)
            except (discord.HTTPException, ValueError):
                log.exception("Could not send departments panel in channel %s", message.channel.id)
            return
        if command == "$dashboard":
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                return
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass
            destination = await dashboard_channel(message.guild)
            if destination is None:
                try:
                    await message.channel.send("I couldn't find the dashboard channel. Please check the configured dashboard channel.", allowed_mentions=NO_PINGS, delete_after=30)
                except discord.HTTPException:
                    pass
                return
            try:
                post = await publish_dashboard(destination, self.user.id)
                await message.channel.send(f"Dashboard sent: {post.jump_url}", allowed_mentions=NO_PINGS, delete_after=20)
            except (discord.HTTPException, ValueError):
                log.exception("Could not publish dashboard in channel %s", DASHBOARD_CHANNEL)
                try:
                    await message.channel.send("I couldn't send the dashboard. Please check my permissions in the dashboard channel.", allowed_mentions=NO_PINGS, delete_after=30)
                except discord.HTTPException:
                    pass
            return
        if command and command.split(None, 1)[0] in global_moderation.GLOBAL_COMMANDS:
            await global_moderation.handle(message, self)
            return
        if command and command.split(None, 1)[0] in moderation.COMMANDS:
            await moderation.handle(message, is_staff(message.author, STAFF_COMMAND_ROLES))
            return
        if command in ("$verify", "$verify lock"):
            await verification_command(message)
            return
        if command == "$svv":
            command = "$ssv"
        if command in SESSION_ART:
            if not is_staff(message.author, STAFF_COMMAND_ROLES):
                await message.channel.send("You need a staff role to use session commands.",
                                           allowed_mentions=NO_PINGS, delete_after=15)
                return
            if command in ("$ssu", "$ssd"):
                try:
                    await message.delete()
                except discord.NotFound:
                    pass
                except discord.Forbidden:
                    pass
                try:
                    await change_session(message, command)
                except discord.HTTPException:
                    log.exception("Could not finish session transition %s", command)
                    await message.channel.send("Staff: I couldn't finish updating the session. Check the sessions channel and ER:LC server before retrying.",
                                               allowed_mentions=NO_PINGS, delete_after=30)
                return
            global last_vote_channel
            last_vote_channel = message.channel
            mentions = NO_PINGS
            if command == "$ssv":
                mentions = vote_allowed_mentions()
            await deliver_panel(message.channel, view=announcement_view(command), nonce=message.id, allowed_mentions=mentions)
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            return
        if command == "$sessioninfo":
            if is_staff(message.author, STAFF_COMMAND_ROLES):
                try:
                    await message.delete()
                except discord.HTTPException:
                    pass
                try:
                    await sync_session(message.channel, self.user.id, command_id=message.id)
                except discord.Forbidden:
                    log.warning("Missing permission to reconcile session panels in %s", message.channel.id)
            return
        if command != "$assistance":
            return
        if not is_staff(message.author, STAFF_COMMAND_ROLES):
            return
        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound):
            pass
        try:
            existing = await find_panel(message.channel, self.user.id)
        except discord.Forbidden:
            existing = None
        if existing:
            await refresh_panel(existing)
        else:
            await deliver_panel(message.channel, view=Assistance(), allowed_mentions=NO_PINGS)

    async def on_voice_state_update(self, member, before, after):
        if member.guild.id != GUILD or member.bot:
            return
        try:
            await self.voice_overflow.handle(member.guild, before.channel, after.channel)
        except (discord.HTTPException, OSError, ValueError):
            log.exception("Could not update numbered overflow voice channels")
        before_channel_id = before.channel.id if before.channel else None
        after_channel_id = after.channel.id if after.channel else None
        if after_channel_id != FACULTY_TEAM_CHANNEL or before_channel_id == FACULTY_TEAM_CHANNEL:
            return

        # Discord permits only one voice connection per bot in a server. Keep
        # dispatch continuously available rather than moving away for greetings.
        if getattr(self, "dispatch_connection", None) is not None:
            log.info("Faculty voice greeting skipped while 911 dispatch is active")
            return

        channel = member.guild.get_channel(FACULTY_TEAM_CHANNEL)
        if channel is None:
            try:
                channel = await member.guild.fetch_channel(FACULTY_TEAM_CHANNEL)
            except discord.HTTPException:
                log.exception("Could not fetch Faculty Team voice channel %s", FACULTY_TEAM_CHANNEL)
                return
        if not isinstance(channel, discord.VoiceChannel):
            log.error("Faculty Team destination %s is not a voice channel (type %s)",
                      FACULTY_TEAM_CHANNEL, type(channel).__name__)
            return

        bot_member = member.guild.me
        permissions = channel.permissions_for(bot_member) if bot_member else None
        log.warning(
            "Faculty voice access check: connect=%s speak=%s",
            permissions.connect if permissions else "unknown",
            permissions.speak if permissions else "unknown",
        )

        async with faculty_voice_lock:
            voice_client = member.guild.voice_client
            should_disconnect = False
            previous_voice_channel = None
            try:
                audio_bytes = await faculty_prompt_audio(member.display_name or member.name)
                if voice_client and voice_client.is_connected():
                    if voice_client.is_playing():
                        return
                    if voice_client.channel.id != channel.id:
                        previous_voice_channel = voice_client.channel
                        await voice_client.move_to(channel)
                else:
                    voice_client = await channel.connect(timeout=20, reconnect=False, self_deaf=True)
                    should_disconnect = True
                bot_voice_state = bot_member.voice if bot_member else None
                log.warning(
                    "Faculty voice state after connect: muted=%s self_muted=%s deafened=%s self_deafened=%s audio_bytes=%s",
                    bot_voice_state.mute if bot_voice_state else "unknown",
                    bot_voice_state.self_mute if bot_voice_state else "unknown",
                    bot_voice_state.deaf if bot_voice_state else "unknown",
                    bot_voice_state.self_deaf if bot_voice_state else "unknown",
                    len(audio_bytes),
                )

                transport = getattr(voice_client, "_connection", None)
                if transport is None:
                    raise RuntimeError("Discord voice transport is unavailable after connecting.")
                encryption_deadline = time.monotonic() + 10
                while not getattr(transport, "can_encrypt", False):
                    if time.monotonic() >= encryption_deadline:
                        protocol = getattr(transport, "dave_protocol_version", 0)
                        session = getattr(transport, "dave_session", None)
                        session_ready = getattr(session, "ready", False)
                        raise RuntimeError(
                            f"Discord voice encryption did not become ready "
                            f"(DAVE protocol={protocol}, session_ready={session_ready})."
                        )
                    await asyncio.sleep(0.1)
                log.warning(
                    "Faculty voice transport ready: DAVE protocol=%s can_encrypt=%s",
                    getattr(transport, "dave_protocol_version", "unknown"),
                    getattr(transport, "can_encrypt", "unknown"),
                )

                source = discord.FFmpegOpusAudio(
                    io.BytesIO(audio_bytes),
                    executable=imageio_ffmpeg.get_ffmpeg_exe(),
                    before_options="-f mp3",
                    pipe=True,
                    bitrate=64,
                )
                playback_finished = asyncio.Event()
                loop = asyncio.get_running_loop()

                def after_playback(error):
                    if error:
                        log.error("Faculty Team voice playback failed: %s", error)
                    loop.call_soon_threadsafe(playback_finished.set)

                voice_client.play(source, after=after_playback)
                await asyncio.wait_for(playback_finished.wait(), timeout=30)
                log.info("Spoke the Faculty Team greeting in voice channel %s", FACULTY_TEAM_CHANNEL)
            except Exception:
                log.exception("Could not play the Faculty Team voice greeting")
            finally:
                if voice_client and voice_client.is_connected() and (should_disconnect or previous_voice_channel):
                    if voice_client.is_playing():
                        voice_client.stop()
                    try:
                        if should_disconnect:
                            await voice_client.disconnect(force=True)
                        elif previous_voice_channel is not None:
                            await voice_client.move_to(previous_voice_channel)
                    except discord.HTTPException:
                        log.exception("Could not restore voice connection after Faculty Team greeting %s",
                                      FACULTY_TEAM_CHANNEL)

    async def on_member_join(self, member):
        if member.guild.id != GUILD or member.bot:
            return
        role = member.guild.get_role(MEMBER)
        if role:
            try:
                await member.add_roles(role, reason="WSRP member joined")
            except discord.HTTPException:
                log.exception("Could not assign the member role to %s", member.id)
        else:
            log.error("Member role %s is missing", MEMBER)
        channel = member.guild.get_channel_or_thread(WELCOME)
        if channel is None:
            try:
                channel = await member.guild.fetch_channel(WELCOME)
            except discord.HTTPException:
                log.exception("Could not fetch welcome channel %s", WELCOME)
                return
        if isinstance(channel, discord.abc.Messageable):
            view = discord.ui.LayoutView()
            count = member.guild.member_count
            count_label = f"Members: {count:,}" if count is not None else "Members: unavailable"
            view.add_item(discord.ui.Container(
                discord.ui.TextDisplay(
                    f"<:crp:1582896966520672277> Welcome {member.mention} to **Carolina Roleplay**! "
                    "We hope you enjoy your stay."
                ),
                discord.ui.ActionRow(
                    discord.ui.Button(label=count_label, style=discord.ButtonStyle.secondary, disabled=True),
                    discord.ui.Button(
                        label="Assistance",
                        url=f"https://discord.com/channels/{GUILD}/1579408792754323456",
                    ),
                    discord.ui.Button(
                        label="Dashboard",
                        url=f"https://discord.com/channels/{GUILD}/{DASHBOARD_CHANNEL}",
                    ),
                ),
            ))
            try:
                await channel.send(view=view, allowed_mentions=discord.AllowedMentions(users=[member]))
                log.info("Sent welcome message for %s in channel %s", member.id, WELCOME)
            except discord.HTTPException:
                log.exception("Could not send welcome message for %s in channel %s", member.id, WELCOME)
        else:
            log.error("Welcome destination %s is not messageable (type %s)", WELCOME, type(channel).__name__)


if __name__ == "__main__":
    intents = discord.Intents.default()
    intents.members = True
    intents.message_content = True
    intents.voice_states = True
    intents.presences = PRESENCE_INTENT_ENABLED
    WSRP(intents=intents, allowed_mentions=NO_PINGS).run(os.environ["DISCORD_TOKEN"])
