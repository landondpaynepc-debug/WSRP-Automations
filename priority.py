"""Persistent priority requests, staff review, and ER:LC timers."""
import asyncio
import io
import json
import logging
import os
from pathlib import Path
import re
import time
import uuid

import aiohttp
import discord

GUILD_ID = 1579407108598669435
REVIEW_CHANNEL = 1586975043131412680
REVIEW_ROLE = 1579408438579044412
BYPASS_ROLES = {1583015490224390224, 1582917118335123628, 1582215721008627825}
ONLINE = "<:pronline:1586669466912034926>"
OFFLINE = "<:proffline:1586669523485065377>"
LOGO = "<:crp:1582896966520672277>"
BANNER_URL = ("https://media.discordapp.net/attachments/1582890923380052100/1586642918473465877/"
    "jk7cS6gUkQwAAACV0RVh0ZGF0ZTpjcmVhdGUAMjAyNi0xMi0yN1QwNzoxMjowOSswMDowMGvrJQEAAAAldEVYdGRhdGU6bW9kaWZ5ADIwMjYtMTItMjdUMDc6MTI6MDkrMDA6MDAatp29AAAAKHRFWHRkYXRlOnRpbWVzdGFtcAAyMDI2LTEyLTI3VDA3OjEyOjA5KzAwOjAwTaO8YgAAAB50RVh0aWNjOmNvcHlyaWdodABHb29nbGUgSW5jLiAyMDE2rAszOAAAABR0RVh0aWNjOmRlc2NyaXB0aW9uAHNSR0K6kHMHAAAAAElFTkSuQmCC.png"
    "?ex=6b32b49e&is=6b31631e&hm=b9f0374025f650eb53caaebdbc4719c9a24d2db4023b6e83d95cb7a301ad7215&format=webp&quality=lossless")
STATE_PATH = Path(os.getenv("PRIORITY_STATE_FILE", "/var/data/carolina-priority.json"))
BANNER_PATH = Path(os.getenv("PRIORITY_BANNER_FILE", "/var/data/carolina-priority-banner.webp"))
NO_PINGS = discord.AllowedMentions.none()
SCENES = ("Hostage Scene", "Bank Robbery", "Police Chase", "Store Robbery", "Major Pursuit", "Other Major Scene")
log = logging.getLogger("discord.client")


def safe(value, limit=500):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(value)))[:limit]


def has_role(member, role_ids):
    return any(role.id in role_ids for role in getattr(member, "roles", ()))


def eligible(interaction):
    return interaction.guild_id == GUILD_ID and interaction.guild is not None


class PriorityPanel(discord.ui.LayoutView):
    def __init__(self, manager=None):
        super().__init__(timeout=None)
        state = manager.state if manager else {}
        regular, bypass = state.get("regular"), state.get("bypass")
        pending = sum(1 for item in state.get("requests", {}).values() if item.get("status") == "pending")
        reg_text = (f"{OFFLINE} **Priority Status: Active**\n**Current priority:** `{safe(regular['username'], 30)}`\n"
                    f"**Scene:** {safe(regular['scene'], 100)}\n**Estimated end:** <t:{int(regular['ends_at'])}:R>"
                    if regular else f"{ONLINE} **Priority Status: Available**\nNo regular priority is active.")
        bypass_text = (f"{OFFLINE} **Bypass Status: Active**\n`{safe(bypass['username'], 30)}` is allowed priority."
                       if bypass else f"{ONLINE} **Bypass Status: Available**\nOne bypass slot is available for eligible members.")
        card = discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://carolina-priority-banner.webp", description="Carolina Roleplay Priority")),
            discord.ui.Separator(),
            discord.ui.TextDisplay(f"## {LOGO} Carolina Roleplay | Priority System\nRequest approval before starting a major scene. Eligible members may use one bypass slot. Staff review regular requests."),
            discord.ui.Separator(),
            discord.ui.TextDisplay(reg_text),
            discord.ui.TextDisplay(f"**Priority Queue:** {pending} pending request{'s' if pending != 1 else ''}"),
            discord.ui.TextDisplay(bypass_text),
            discord.ui.Separator(),
            discord.ui.ActionRow(
                PanelButton("Request Priority", "carolina:priority:request:v1", "request"),
                PanelButton("Priority Queue", "carolina:priority:queue:v1", "queue"),
                PanelButton("Log Bypass", "carolina:priority:bypass:v1", "bypass"),
                PanelButton("End Bypass", "carolina:priority:end-bypass:v1", "end"),
            ),
            discord.ui.TextDisplay("-# Carolina Roleplay | Priority System"),
        )
        self.add_item(card)


class PanelButton(discord.ui.Button):
    def __init__(self, label, custom_id, action):
        super().__init__(label=label, custom_id=custom_id, style=discord.ButtonStyle.secondary)
        self.action = action

    async def callback(self, interaction):
        if not eligible(interaction):
            return await interaction.response.send_message("Use this panel in the Carolina Roleplay server.", ephemeral=True)
        manager = interaction.client.priority_manager
        if not manager.available:
            return await interaction.response.send_message("Priority storage is unavailable. Please contact staff.", ephemeral=True)
        if self.action == "queue":
            pending = [item for item in manager.state["requests"].values() if item.get("status") == "pending"]
            body = "\n".join(f"• `{safe(item['username'], 30)}` — {safe(item['scene'], 100)}" for item in pending[:20]) or "There are no pending requests."
            if len(pending) > 20:
                body += f"\nAnd {len(pending) - 20} more."
            return await interaction.response.send_message(f"**Priority Queue**\n{body}", ephemeral=True, allowed_mentions=NO_PINGS)
        if self.action == "end":
            return await manager.end_bypass(interaction)
        if self.action == "bypass" and not has_role(interaction.user, BYPASS_ROLES):
            return await interaction.response.send_message("You need an eligible bypass role to use this option.", ephemeral=True)
        view = discord.ui.View(timeout=300)
        view.add_item(SceneSelect(self.action == "bypass"))
        await interaction.response.send_message("Choose the kind of priority scene:", view=view, ephemeral=True)


class SceneSelect(discord.ui.Select):
    def __init__(self, bypass):
        super().__init__(placeholder="Choose a priority scene", options=[discord.SelectOption(label=scene, value=scene) for scene in SCENES])
        self.bypass = bypass

    async def callback(self, interaction):
        await interaction.response.send_modal(PriorityForm(self.values[0], self.bypass))


class PriorityForm(discord.ui.Modal, title="Priority Scene Details"):
    username = discord.ui.TextInput(label="Your Roblox username", max_length=20, placeholder="Your exact Roblox username")
    activity = discord.ui.TextInput(label="What do you want to do?", style=discord.TextStyle.paragraph, max_length=500)
    details = discord.ui.TextInput(label="Extra information", style=discord.TextStyle.paragraph, max_length=500, required=False)

    def __init__(self, scene, bypass):
        super().__init__(timeout=300)
        self.scene, self.bypass = scene, bypass

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        username = str(self.username).strip()
        activity, details = str(self.activity).strip(), str(self.details).strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username) or not activity:
            return await interaction.followup.send("Enter a valid Roblox username and describe your scene.", ephemeral=True)
        manager = interaction.client.priority_manager
        if not eligible(interaction) or not manager.available:
            return await interaction.followup.send("The priority system is unavailable here.", ephemeral=True)
        if self.bypass:
            await manager.submit_bypass(interaction, username, self.scene, activity, details)
        else:
            await manager.submit_request(interaction, username, self.scene, activity, details)


def review_embed(item):
    embed = discord.Embed(title="Priority Request | " + item["status"].title(),
                          description=f"**Requester:** <@{item['user_id']}>\n**Roblox username:** `{safe(item['username'], 30)}`\n"
                                      f"**Scene:** {safe(item['scene'], 100)}\n\n**Plan:** {safe(item['activity'])}\n\n"
                                      f"**Extra information:** {safe(item['details']) if item['details'] else 'None'}")
    embed.set_footer(text=f"Request ID: {item['id']}")
    return embed


class ReviewView(discord.ui.View):
    def __init__(self, request_id):
        super().__init__(timeout=None)
        for label, action, style in (("Approve", "approve", discord.ButtonStyle.success), ("Deny", "deny", discord.ButtonStyle.danger)):
            self.add_item(ReviewButton(label, action, style, request_id))


class ReviewButton(discord.ui.Button):
    def __init__(self, label, action, style, request_id):
        super().__init__(label=label, style=style, custom_id=f"carolina:priority:{action}:{request_id}")
        self.action, self.request_id = action, request_id

    async def callback(self, interaction):
        await interaction.client.priority_manager.review(interaction, self.request_id, self.action == "approve")


class PriorityManager:
    def __init__(self, client, send_command):
        self.client, self.send_command = client, send_command
        self.state = {"version": 1, "regular": None, "bypass": None, "requests": {}, "panels": []}
        self.available = True
        self.lock = asyncio.Lock()
        self.refresh_lock = asyncio.Lock()
        self.banner_lock = asyncio.Lock()
        self.task = None

    def save(self):
        if not self.available or not STATE_PATH.parent.is_dir():
            raise OSError("Priority storage is unavailable")
        temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(self.state, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, STATE_PATH)

    def start(self):
        try:
            if STATE_PATH.exists():
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("requests"), dict) or not isinstance(data.get("panels"), list):
                    raise ValueError("Invalid priority state")
                self.state = data
            self.client.add_view(PriorityPanel(self))
            for item in self.state["requests"].values():
                if item.get("status") == "pending" and item.get("message_id"):
                    self.client.add_view(ReviewView(item["id"]), message_id=item["message_id"])
            self.task = asyncio.create_task(self.run())
        except (OSError, ValueError, TypeError, KeyError):
            self.available = False
            log.exception("Could not load priority state")

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def cache_banner(self):
        async with self.banner_lock:
            if BANNER_PATH.is_file():
                return BANNER_PATH.read_bytes()
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.get(BANNER_URL, allow_redirects=True) as response:
                    response.raise_for_status()
                    data = await response.read()
                    if not data or len(data) > 8_000_000 or not response.headers.get("Content-Type", "").startswith("image/"):
                        raise ValueError("Invalid priority banner")
            if not BANNER_PATH.parent.is_dir():
                raise OSError("Priority banner storage is unavailable")
            temp = BANNER_PATH.with_name(BANNER_PATH.name + ".tmp")
            temp.write_bytes(data)
            os.replace(temp, BANNER_PATH)
            return data

    async def publish(self, channel):
        data = await self.cache_banner()
        post = await channel.send(view=PriorityPanel(self),
                                  file=discord.File(io.BytesIO(data), filename="carolina-priority-banner.webp"),
                                  allowed_mentions=NO_PINGS)
        try:
            async with self.lock:
                info = {"channel_id": channel.id, "message_id": post.id}
                self.state["panels"].append(info)
                try:
                    self.save()
                except OSError:
                    self.state["panels"].remove(info)
                    raise
        except OSError:
            try:
                await post.delete()
            except discord.HTTPException:
                log.exception("Could not delete an unsaved priority panel")
            raise
        return post

    async def refresh_panels(self):
        async with self.refresh_lock:
            for info in list(self.state["panels"]):
                try:
                    channel = self.client.get_channel(info["channel_id"]) or await self.client.fetch_channel(info["channel_id"])
                    post = await channel.fetch_message(info["message_id"])
                    await post.edit(view=PriorityPanel(self), allowed_mentions=NO_PINGS)
                except discord.NotFound:
                    async with self.lock:
                        if info in self.state["panels"]:
                            self.state["panels"].remove(info)
                            self.save()
                except (discord.HTTPException, OSError):
                    log.exception("Could not refresh priority panel %s", info["message_id"])

    async def submit_request(self, interaction, username, scene, activity, details):
        async with self.lock:
            if any(i["user_id"] == interaction.user.id and i.get("status") == "pending" for i in self.state["requests"].values()):
                return await interaction.followup.send("You already have a pending priority request.", ephemeral=True)
            request_id = uuid.uuid4().hex
            item = {"id": request_id, "user_id": interaction.user.id, "username": username, "scene": scene,
                    "activity": activity, "details": details, "status": "pending", "message_id": None}
            self.state["requests"][request_id] = item
            post = None
            try:
                self.save()
                channel = self.client.get_channel(REVIEW_CHANNEL) or await self.client.fetch_channel(REVIEW_CHANNEL)
                if getattr(getattr(channel, "guild", None), "id", None) != GUILD_ID:
                    raise ValueError("Priority review channel is not in the main server")
                post = await channel.send(embed=review_embed(item), view=ReviewView(request_id), allowed_mentions=NO_PINGS)
                item["message_id"] = post.id
                self.save()
            except (discord.HTTPException, OSError, ValueError):
                log.exception("Could not submit priority request")
                if post is not None:
                    try:
                        await post.delete()
                    except discord.HTTPException:
                        log.exception("Could not remove an incomplete priority review")
                self.state["requests"].pop(request_id, None)
                try:
                    self.save()
                except OSError:
                    log.exception("Could not remove incomplete priority request")
                return await interaction.followup.send("I couldn't send your request to staff. Please try again or contact staff.", ephemeral=True)
        await interaction.followup.send("Your priority request was sent to staff for review.", ephemeral=True)
        await self.refresh_panels()

    async def submit_bypass(self, interaction, username, scene, activity, details):
        if not has_role(interaction.user, BYPASS_ROLES):
            return await interaction.followup.send("You no longer have an eligible bypass role.", ephemeral=True)
        async with self.lock:
            if self.state["bypass"] is not None:
                return await interaction.followup.send("The bypass slot is already in use.", ephemeral=True)
            self.state["bypass"] = {"user_id": interaction.user.id, "username": username, "scene": scene,
                                    "activity": activity, "details": details}
            try:
                self.save()
            except OSError:
                self.state["bypass"] = None
                return await interaction.followup.send("I couldn't save the bypass. Please contact staff.", ephemeral=True)
        await interaction.followup.send(f"Bypass logged. `{safe(username, 30)}` is allowed priority.", ephemeral=True)
        await self.refresh_panels()

    async def end_bypass(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            bypass = self.state.get("bypass")
            if not bypass:
                return await interaction.followup.send("There is no active bypass.", ephemeral=True)
            if interaction.user.id != bypass["user_id"] and not has_role(interaction.user, {REVIEW_ROLE}):
                return await interaction.followup.send("Only the bypass holder or priority staff can end it.", ephemeral=True)
            self.state["bypass"] = None
            try:
                self.save()
            except OSError:
                self.state["bypass"] = bypass
                return await interaction.followup.send("I couldn't save that change. Please contact staff.", ephemeral=True)
        await interaction.followup.send("The bypass priority has ended.", ephemeral=True)
        await self.refresh_panels()

    async def review(self, interaction, request_id, approve):
        if not eligible(interaction) or interaction.channel_id != REVIEW_CHANNEL or not has_role(interaction.user, {REVIEW_ROLE}):
            return await interaction.response.send_message("Only the designated staff role can review priority requests here.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            item = self.state["requests"].get(request_id)
            if not item or item.get("status") != "pending" or item.get("message_id") != interaction.message.id:
                return await interaction.followup.send("This request is no longer pending.", ephemeral=True)
            if approve and self.state["regular"] is not None:
                return await interaction.followup.send("A regular priority is already active. Review this request after it ends.", ephemeral=True)
            if approve:
                ok, delay = await self.send_command(":prty 1800")
                if not ok:
                    return await interaction.followup.send("ER:LC did not confirm the priority command. The request is still pending; check the game before retrying.", ephemeral=True)
                now = time.time()
                self.state["regular"] = {"user_id": item["user_id"], "username": item["username"], "scene": item["scene"],
                    "phase": "initial", "ends_at": now + 2700, "extension_at": now + 1800,
                    "next_extension_retry": 0, "next_announcement_retry": 0, "announcement_pending": True}
            item["status"] = "approved" if approve else "denied"
            item["reviewed_by"] = interaction.user.id
            try:
                self.save()
            except OSError:
                log.exception("Could not save priority review after ER:LC command")
                return await interaction.followup.send("I couldn't save the result. Check the game and contact an administrator before retrying.", ephemeral=True)
        try:
            await interaction.message.edit(embed=review_embed(item), view=None, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            log.exception("Could not update priority review message")
        try:
            user = self.client.get_user(item["user_id"]) or await self.client.fetch_user(item["user_id"])
            await user.send(f"Your Carolina Roleplay priority request for **{safe(item['scene'], 100)}** was **{'approved' if approve else 'denied'}**.", allowed_mentions=NO_PINGS)
            dm_note = "The requester was notified by DM."
        except discord.HTTPException:
            dm_note = "I couldn't DM the requester; their DMs may be closed."
        await interaction.followup.send(f"Request {'approved' if approve else 'denied'}. {dm_note}", ephemeral=True)
        await self.refresh_panels()

    async def tick(self):
        changed = False
        async with self.lock:
            item = self.state.get("regular")
            if not item:
                return
            now = time.time()
            if now >= item["ends_at"]:
                self.state["regular"] = None
                self.state["bypass"] = None
                self.save()
                changed = True
            elif item["phase"] == "initial" and now >= item["extension_at"]:
                if now >= item.get("next_extension_retry", 0):
                    ok, delay = await self.send_command(":prty 900")
                    if ok:
                        item["phase"] = "extended"
                        item["ends_at"] = time.time() + 900
                        item["next_extension_retry"] = 0
                        changed = True
                    else:
                        item["next_extension_retry"] = now + max(15, delay)
                        log.warning("ER:LC priority extension was not confirmed; retrying")
                    self.save()
            elif item.get("announcement_pending") and now >= item.get("next_announcement_retry", 0):
                ok, delay = await self.send_command(f":h Priority: {item['username']} has priority.")
                if ok:
                    item["announcement_pending"] = False
                    item["next_announcement_retry"] = 0
                else:
                    item["next_announcement_retry"] = now + max(15, delay)
                self.save()
        if changed:
            await self.refresh_panels()

    async def run(self):
        await self.client.wait_until_ready()
        try:
            await self.cache_banner()
            log.info("Priority banner cached")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            log.exception("Could not cache priority banner")
        await self.refresh_panels()
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("Priority timer failed; will retry")
            await asyncio.sleep(10)
