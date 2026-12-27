"""Persistent, button-based giveaways for Carolina Roleplay."""
import asyncio
import json
import logging
import os
from pathlib import Path
import random
import time
import uuid

import discord

from polls import duration_seconds

STATE_PATH = Path(os.getenv("GIVEAWAY_STATE_FILE", "/var/data/carolina-giveaways.json"))
BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-giveaways.png"
GIVEAWAY_ROLE = 1584008057711755444
NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger(__name__)


def parse_command(content):
    parts = content.strip().split(maxsplit=3)
    if len(parts) != 4 or parts[0].lower() != "$giveaway":
        raise ValueError("Usage: `$giveaway 7d 1 10k Robux`")
    seconds = duration_seconds(parts[1])
    if not parts[2].isdigit() or not 1 <= int(parts[2]) <= 20:
        raise ValueError("Choose between 1 and 20 winners.")
    prize = parts[3].strip()
    if not prize or len(prize) > 200:
        raise ValueError("Enter a prize of up to 200 characters.")
    return seconds, int(parts[2]), prize


def giveaway_text(item):
    ended = item.get("closed", False)
    end = int(item["ends_at"])
    description = (
        f"**{'Ended' if ended else 'Ends'}:** <t:{end}:R> (<t:{end}:f>)\n"
        f"**Hosted by:** <@{item['host_id']}>\n"
        f"**Entries:** {len(item['entries'])}\n"
        f"**Winners:** {item['winner_count']}"
    )
    if ended:
        winners = item.get("winners", [])
        description += "\n\n**Result:** " + (", ".join(f"<@{user_id}>" for user_id in winners)
                                                   if winners else "No valid entries.")
    return f"## {discord.utils.escape_markdown(item['prize'])}\n<@&{GIVEAWAY_ROLE}>\n\n{description}"


async def announce_winners(post, item):
    winners = item.get("winners", [])
    prize = discord.utils.escape_mentions(discord.utils.escape_markdown(item["prize"]))
    if winners:
        names = ", ".join(f"<@{user_id}>" for user_id in winners)
        text = f"🎉 Congratulations {names}! You won **{prize}**! Please contact the giveaway host to claim your prize."
    else:
        text = f"The **{prize}** giveaway has ended with no entries, so no winner was selected."
    await post.reply(text, mention_author=False,
                     allowed_mentions=discord.AllowedMentions(everyone=False, roles=False,
                         users=[discord.Object(id=user_id) for user_id in winners], replied_user=False))


class EnterButton(discord.ui.Button):
    def __init__(self, manager, giveaway_id, *, disabled=False):
        super().__init__(label="Enter", emoji="🎉", style=discord.ButtonStyle.secondary,
                         custom_id=f"crp:giveaway:{giveaway_id}", disabled=disabled)
        self.manager, self.giveaway_id = manager, giveaway_id

    async def callback(self, interaction):
        await self.manager.enter(interaction, self.giveaway_id)


class GiveawayView(discord.ui.LayoutView):
    def __init__(self, manager, giveaway_id, item, *, disabled=False):
        super().__init__(timeout=None)
        count = len(item["entries"])
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Giveaways")),
            discord.ui.Separator(),
            discord.ui.TextDisplay(giveaway_text(item)),
            discord.ui.Separator(),
            discord.ui.ActionRow(
                EnterButton(manager, giveaway_id, disabled=disabled),
                discord.ui.Button(label=f"{count} {'Entry' if count == 1 else 'Entries'}",
                                  style=discord.ButtonStyle.secondary, disabled=True),
            ),
            discord.ui.TextDisplay("-# Carolina Roleplay | Giveaway"),
        ))


async def update_post(post, manager, giveaway_id, item):
    kwargs = {"view": GiveawayView(manager, giveaway_id, item, disabled=item.get("closed", False)),
              "allowed_mentions": NO_PINGS}
    if not getattr(getattr(post, "flags", None), "components_v2", False):
        kwargs.update(content=None, embed=None, attachments=[])
    await post.edit(**kwargs)


class GiveawayManager:
    def __init__(self, client):
        self.client = client
        self.items = {}
        self.lock = asyncio.Lock()
        self.tasks = set()
        self.storage_error = None

    def save(self):
        if self.storage_error or not STATE_PATH.parent.is_dir():
            raise OSError("Giveaway storage is unavailable")
        temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            json.dump({"version": 1, "giveaways": self.items}, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, STATE_PATH)

    def start(self):
        try:
            if STATE_PATH.exists():
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("giveaways"), dict):
                    raise ValueError("Invalid giveaway data")
                self.items = data["giveaways"]
            for giveaway_id, item in self.items.items():
                if not item.get("display_closed"):
                    self.client.add_view(GiveawayView(self, giveaway_id, item))
                    self.schedule(giveaway_id)
                    self.track(self.refresh(giveaway_id))
        except (OSError, ValueError, TypeError, KeyError):
            self.storage_error = "Giveaway storage could not be loaded"
            log.exception("Could not load saved giveaways")

    def schedule(self, giveaway_id):
        self.track(self.expire(giveaway_id))

    def track(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def refresh(self, giveaway_id):
        await self.client.wait_until_ready()
        async with self.lock:
            item = self.items.get(giveaway_id)
            if not item or item.get("display_closed") or not item.get("message_id"):
                return
            try:
                channel = self.client.get_channel(item["channel_id"])
                if channel is None:
                    channel = await self.client.fetch_channel(item["channel_id"])
                post = await channel.fetch_message(item["message_id"])
                await update_post(post, self, giveaway_id, item)
            except discord.HTTPException:
                log.exception("Could not refresh giveaway %s", giveaway_id)

    async def stop(self):
        for task in self.tasks:
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    async def create(self, channel, host_id, seconds, winner_count, prize):
        giveaway_id = uuid.uuid4().hex
        item = {"prize": prize, "host_id": host_id, "winner_count": winner_count, "entries": [],
                "guild_id": channel.guild.id, "channel_id": channel.id, "message_id": None,
                "ends_at": int(time.time() + seconds), "closed": False, "display_closed": False}
        async with self.lock:
            self.items[giveaway_id] = item
            try:
                self.save()
            except OSError:
                self.items.pop(giveaway_id, None)
                raise
            try:
                post = await channel.send(
                    view=GiveawayView(self, giveaway_id, item),
                    allowed_mentions=discord.AllowedMentions(everyone=False, users=False,
                                                             roles=[discord.Object(id=GIVEAWAY_ROLE)]),
                )
            except (discord.HTTPException, ValueError):
                self.items.pop(giveaway_id, None)
                self.save()
                raise
            item["message_id"] = post.id
            try:
                self.save()
            except OSError:
                log.exception("Could not save giveaway message ID; it can be recovered")
            self.schedule(giveaway_id)
            return post

    async def enter(self, interaction, giveaway_id):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            item = self.items.get(giveaway_id)
            if (not item or interaction.guild_id != item["guild_id"] or interaction.channel_id != item["channel_id"]
                    or (item.get("message_id") and interaction.message.id != item["message_id"])):
                await interaction.followup.send("I couldn't find this giveaway.", ephemeral=True)
                return
            if item.get("closed") or time.time() >= item["ends_at"]:
                await interaction.followup.send("This giveaway has ended.", ephemeral=True)
                return
            user_id = interaction.user.id
            if user_id in item["entries"]:
                await interaction.followup.send("You are already entered in this giveaway.", ephemeral=True)
                return
            item["entries"].append(user_id)
            if not item.get("message_id"):
                item["message_id"] = interaction.message.id
            try:
                self.save()
            except OSError:
                item["entries"].remove(user_id)
                await interaction.followup.send("I couldn't save your entry. Please try again.", ephemeral=True)
                return
            try:
                await update_post(interaction.message, self, giveaway_id, item)
            except discord.HTTPException:
                log.exception("Giveaway %s entry display could not be updated", giveaway_id)
        await interaction.followup.send("You're entered! 🎉", ephemeral=True)

    async def expire(self, giveaway_id):
        await self.client.wait_until_ready()
        while True:
            item = self.items.get(giveaway_id)
            if item is None or item.get("display_closed"):
                return
            await asyncio.sleep(max(0, item["ends_at"] - time.time()))
            async with self.lock:
                item = self.items.get(giveaway_id)
                if item is None or item.get("display_closed"):
                    return
                if not item.get("closed"):
                    item["winners"] = random.SystemRandom().sample(
                        item["entries"], min(item["winner_count"], len(item["entries"])))
                    item["closed"] = True
                    try:
                        self.save()
                    except OSError:
                        item["closed"] = False
                        item.pop("winners", None)
                        log.exception("Could not save giveaway closure %s", giveaway_id)
                        item = None
                if item is not None:
                    try:
                        channel = self.client.get_channel(item["channel_id"])
                        if channel is None:
                            channel = await self.client.fetch_channel(item["channel_id"])
                        if not item.get("message_id"):
                            async for candidate in channel.history(limit=100):
                                if candidate.author.id == self.client.user.id and any(
                                    getattr(button, "custom_id", None) == f"crp:giveaway:{giveaway_id}"
                                    for row in candidate.components for button in row.children
                                ):
                                    item["message_id"] = candidate.id
                                    self.save()
                                    break
                        if not item.get("message_id"):
                            log.warning("Could not locate giveaway %s; retrying", giveaway_id)
                        else:
                            post = await channel.fetch_message(item["message_id"])
                            await update_post(post, self, giveaway_id, item)
                            if not item.get("announcement_sent"):
                                await announce_winners(post, item)
                                item["announcement_sent"] = True
                                self.save()
                            item["display_closed"] = True
                            try:
                                self.save()
                            except OSError:
                                item["display_closed"] = False
                                raise
                            return
                    except discord.NotFound:
                        item["display_closed"] = True
                        try:
                            self.save()
                        except OSError:
                            item["display_closed"] = False
                            log.exception("Could not save deleted giveaway %s", giveaway_id)
                        else:
                            return
                    except (discord.HTTPException, OSError):
                        log.exception("Could not finish giveaway %s; retrying", giveaway_id)
            await asyncio.sleep(60)
