"""Button-based staff-created polls with persistent votes and deadlines."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import time
import uuid

import discord

POLL_ROLE = 1583613189374083113
STATE_PATH = Path(os.getenv("POLL_STATE_FILE", "/var/data/carolina-polls.json"))
NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger(__name__)


def duration_seconds(value):
    match = re.fullmatch(r"\s*(\d+)\s*([mhd])\s*", value.lower())
    if not match:
        raise ValueError("Use a duration such as 1m, 2h, or 1d.")
    seconds = int(match.group(1)) * {"m": 60, "h": 3600, "d": 86400}[match.group(2)]
    if seconds < 60 or seconds > 365 * 86400:
        raise ValueError("Choose a duration from 1 minute to 365 days.")
    return seconds


def parse_form(name, question, options, duration):
    name, question = name.strip(), question.strip()
    answers = [line.strip() for line in options.splitlines() if line.strip()]
    if not name or not question:
        raise ValueError("Enter a poll name and question.")
    if not 2 <= len(answers) <= 5:
        raise ValueError("Enter 2 to 5 answers, one per line.")
    if any(len(option) > 80 for option in answers):
        raise ValueError("Each answer must be 80 characters or fewer.")
    if len({answer.casefold() for answer in answers}) != len(answers):
        raise ValueError("Each poll answer must be different.")
    return name, question, answers, duration_seconds(duration)


def poll_embed(poll):
    closed = poll.get("closed", False) or time.time() >= poll["ends_at"]
    embed = discord.Embed(title=poll["name"], description=poll["question"])
    counts = [0] * len(poll["answers"])
    for choice in poll["votes"].values():
        if isinstance(choice, int) and 0 <= choice < len(counts):
            counts[choice] += 1
    for answer, count in zip(poll["answers"], counts):
        embed.add_field(name=answer, value=f"**{count}** {'vote' if count == 1 else 'votes'}", inline=False)
    status = "Closed" if closed else "Ends"
    embed.set_footer(text=f"{status} • One vote per person; you can change your vote.")
    embed.description += f"\n\n**{status}:** <t:{int(poll['ends_at'])}:R>"
    return embed


class VoteButton(discord.ui.Button):
    def __init__(self, manager, poll_id, index, label, disabled=False):
        super().__init__(label=label, style=discord.ButtonStyle.secondary,
                         custom_id=f"crp:poll:{poll_id}:{index}", disabled=disabled)
        self.manager, self.poll_id, self.index = manager, poll_id, index

    async def callback(self, interaction: discord.Interaction):
        await self.manager.vote(interaction, self.poll_id, self.index)


class PollView(discord.ui.View):
    def __init__(self, manager, poll_id, poll, *, disabled=False):
        super().__init__(timeout=None)
        for index, label in enumerate(poll["answers"]):
            self.add_item(VoteButton(manager, poll_id, index, label, disabled=disabled))


class PollManager:
    def __init__(self, client):
        self.client = client
        self.polls = {}
        self.lock = asyncio.Lock()
        self.storage_error = None
        self.tasks = set()

    def save(self):
        if self.storage_error:
            raise OSError("Poll storage is unavailable")
        if not STATE_PATH.parent.is_dir():
            raise OSError("Poll storage directory is unavailable")
        temp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            json.dump({"version": 1, "polls": self.polls}, stream, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, STATE_PATH)

    def start(self):
        try:
            if STATE_PATH.exists():
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("polls"), dict):
                    raise ValueError("Invalid poll data")
                self.polls = data["polls"]
            for poll_id, poll in self.polls.items():
                self.client.add_view(PollView(self, poll_id, poll))
                if not poll.get("closed") or not poll.get("display_closed"):
                    self.schedule(poll_id)
        except (OSError, ValueError, TypeError, KeyError):
            self.storage_error = "Poll storage could not be loaded"
            log.exception("Could not load saved polls")

    def schedule(self, poll_id):
        task = asyncio.create_task(self.expire(poll_id))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def stop(self):
        for task in self.tasks:
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)

    async def create(self, channel, name, question, answers, seconds):
        poll_id = uuid.uuid4().hex
        poll = {"name": name, "question": question, "answers": answers, "votes": {},
                "guild_id": channel.guild.id, "channel_id": channel.id,
                "message_id": None, "ends_at": int(time.time() + seconds), "closed": False}
        async with self.lock:
            self.polls[poll_id] = poll
            try:
                self.save()
            except OSError:
                self.polls.pop(poll_id, None)
                raise
            try:
                post = await channel.send(
                    content=f"<@&{POLL_ROLE}>", embed=poll_embed(poll), view=PollView(self, poll_id, poll),
                    allowed_mentions=discord.AllowedMentions(everyone=False, users=False,
                                                              roles=[discord.Object(id=POLL_ROLE)]),
                )
            except discord.HTTPException:
                self.polls.pop(poll_id, None)
                self.save()
                raise
            poll["message_id"] = post.id
            try:
                self.save()
            except OSError:
                # The initial record already exists on disk; its message can
                # be recovered from the channel or from the first vote.
                log.exception("Could not save the new poll message ID")
            self.schedule(poll_id)
            return post

    async def vote(self, interaction, poll_id, index):
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.lock:
            poll = self.polls.get(poll_id)
            if (not poll or interaction.guild_id != poll["guild_id"]
                    or interaction.channel_id != poll["channel_id"]
                    or (poll.get("message_id") and interaction.message.id != poll["message_id"])):
                await interaction.followup.send("I couldn't find this poll.", ephemeral=True)
                return
            if poll.get("closed") or time.time() >= poll["ends_at"]:
                await interaction.followup.send("This poll has ended.", ephemeral=True)
                return
            if not 0 <= index < len(poll["answers"]):
                await interaction.followup.send("That answer isn't available.", ephemeral=True)
                return
            voter = str(interaction.user.id)
            old_vote = poll["votes"].get(voter)
            poll["votes"][voter] = index
            if not poll.get("message_id"):
                poll["message_id"] = interaction.message.id
            try:
                self.save()
            except OSError:
                if old_vote is None:
                    poll["votes"].pop(voter, None)
                else:
                    poll["votes"][voter] = old_vote
                await interaction.followup.send("I couldn't save your vote. Please try again.", ephemeral=True)
                return
            try:
                await interaction.message.edit(embed=poll_embed(poll), view=PollView(self, poll_id, poll),
                                               allowed_mentions=NO_PINGS)
            except discord.HTTPException:
                log.exception("Poll %s vote display could not be updated", poll_id)
                await interaction.followup.send("Your vote was saved, but the displayed results couldn't be updated yet.", ephemeral=True)
                return
        await interaction.followup.send(f"Your vote for **{poll['answers'][index]}** was recorded.", ephemeral=True, allowed_mentions=NO_PINGS)

    async def expire(self, poll_id):
        await self.client.wait_until_ready()
        while True:
            poll = self.polls.get(poll_id)
            if poll is None or poll.get("display_closed"):
                return
            await asyncio.sleep(max(0, poll["ends_at"] - time.time()))
            async with self.lock:
                poll = self.polls.get(poll_id)
                if poll is None or poll.get("display_closed"):
                    return
                if not poll.get("closed"):
                    poll["closed"] = True
                    try:
                        self.save()
                    except OSError:
                        poll["closed"] = False
                        log.exception("Could not save poll closure %s", poll_id)
                        poll = None
                if poll is not None:
                    try:
                        channel = self.client.get_channel(poll["channel_id"])
                        if channel is None:
                            channel = await self.client.fetch_channel(poll["channel_id"])
                        if not poll.get("message_id"):
                            async for candidate in channel.history(limit=100):
                                if candidate.author.id == self.client.user.id and any(
                                    item.custom_id == f"crp:poll:{poll_id}:0"
                                    for row in candidate.components for item in row.children
                                    if getattr(item, "custom_id", None)
                                ):
                                    poll["message_id"] = candidate.id
                                    self.save()
                                    break
                        if poll.get("message_id"):
                            post = await channel.fetch_message(poll["message_id"])
                            await post.edit(embed=poll_embed(poll), view=PollView(self, poll_id, poll, disabled=True),
                                            allowed_mentions=NO_PINGS)
                        else:
                            log.warning("Could not find poll message %s", poll_id)
                        poll["display_closed"] = True
                        self.save()
                        return
                    except discord.NotFound:
                        poll["display_closed"] = True
                        try:
                            self.save()
                        except OSError:
                            log.exception("Could not save deleted poll state %s", poll_id)
                        return
                    except (discord.HTTPException, OSError):
                        log.exception("Could not update expired poll %s; retrying", poll_id)
            await asyncio.sleep(60)


class PollModal(discord.ui.Modal, title="Create a Poll"):
    name = discord.ui.TextInput(label="Poll name", default="Carolina Polls", max_length=100)
    question = discord.ui.TextInput(label="Poll question", style=discord.TextStyle.paragraph, max_length=1000)
    answers = discord.ui.TextInput(label="Poll answers (one per line, 2–5)", style=discord.TextStyle.paragraph,
                                   placeholder="Yes\nNo\nMaybe", max_length=410)
    duration = discord.ui.TextInput(label="Poll duration", placeholder="Examples: 1m, 2h, 1d", max_length=8)

    def __init__(self, manager, channel, prompt):
        super().__init__(timeout=600)
        self.manager, self.channel, self.prompt = manager, channel, prompt

    async def on_submit(self, interaction: discord.Interaction):
        try:
            name, question, answers, seconds = parse_form(str(self.name), str(self.question), str(self.answers), str(self.duration))
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            post = await self.manager.create(self.channel, name, question, answers, seconds)
        except (OSError, discord.HTTPException, ValueError):
            log.exception("Could not create poll")
            await interaction.followup.send("I couldn't publish the poll. Please check my permissions and try again.", ephemeral=True)
            return
        await interaction.followup.send(f"Poll posted: {post.jump_url}", ephemeral=True)
        try:
            await self.prompt.delete()
        except discord.HTTPException:
            pass


class CreatePollView(discord.ui.View):
    def __init__(self, manager, author_id, channel):
        super().__init__(timeout=600)
        self.manager, self.author_id, self.channel = manager, author_id, channel

    @discord.ui.button(label="Create Poll", style=discord.ButtonStyle.secondary)
    async def create(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Only the person who ran the command can complete this form.", ephemeral=True)
            return
        await interaction.response.send_modal(PollModal(self.manager, self.channel, interaction.message))

