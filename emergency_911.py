"""Roleplay emergency calls delivered to the 911 voice channel and its chat."""
import asyncio
import io
import logging
import time

import discord
import edge_tts
import imageio_ffmpeg
from discord import app_commands

MAIN_GUILD = 1579407108598669435
VOICE_CHANNEL = 1582201058795593838
VOICE_NAME = "en-US-GuyNeural"
log = logging.getLogger(__name__)
NO_PINGS = discord.AllowedMentions.none()


def make_report(caller, caller_name, incident, location, description, hazards):
    embed = discord.Embed(title="911 Call | Carolina Roleplay",
                          description="A new roleplay emergency call has been received.",
                          timestamp=discord.utils.utcnow())
    embed.add_field(name="Reported by", value=caller.mention, inline=True)
    embed.add_field(name="In-game name", value=caller_name, inline=True)
    embed.add_field(name="Location / postal", value=location, inline=True)
    embed.add_field(name="What is happening?", value=incident, inline=False)
    embed.add_field(name="Suspect or vehicle", value=description or "Not provided", inline=False)
    embed.add_field(name="Injuries or hazards", value=hazards or "Not provided", inline=False)
    embed.set_footer(text="Carolina Roleplay | 911 Dispatch")
    return embed


def spoken_report(caller, caller_name, incident, location, description, hazards):
    parts = ["Attention units. A new 911 call has been received.",
             f"Reported by {caller.display_name}. In game name: {caller_name}.",
             f"Location: {location}.", f"Report: {incident}."]
    if description:
        parts.append(f"Suspect or vehicle: {description}.")
    if hazards:
        parts.append(f"Injuries or hazards: {hazards}.")
    return " ".join(parts)


async def play_report(guild, channel, text, voice_lock):
    """Speak a report without interrupting the Faculty Team voice greeting."""
    async with voice_lock:
        audio = io.BytesIO()
        async with asyncio.timeout(30):
            async for chunk in edge_tts.Communicate(text, VOICE_NAME).stream():
                if chunk.get("type") == "audio":
                    audio.write(chunk.get("data", b""))
        if not audio.tell():
            raise RuntimeError("No speech audio was produced")
        voice = guild.voice_client
        started = False
        try:
            if voice and voice.is_connected():
                if voice.is_playing() or voice.is_paused():
                    raise RuntimeError("The bot is already playing audio")
                if voice.channel.id != channel.id:
                    await voice.move_to(channel)
            else:
                if voice is not None:
                    await voice.disconnect(force=True)
                voice = await channel.connect(timeout=20, reconnect=False, self_deaf=True)

            transport = getattr(voice, "_connection", None)
            if transport is None:
                raise RuntimeError("Discord voice transport is unavailable")
            deadline = time.monotonic() + 10
            while not getattr(transport, "can_encrypt", False):
                if time.monotonic() >= deadline:
                    raise RuntimeError("Discord voice encryption did not become ready")
                await asyncio.sleep(0.1)

            source = discord.FFmpegOpusAudio(io.BytesIO(audio.getvalue()), pipe=True,
                                             executable=imageio_ffmpeg.get_ffmpeg_exe(),
                                             before_options="-f mp3", bitrate=64)
            loop = asyncio.get_running_loop()
            finished = loop.create_future()

            def done(error):
                def complete():
                    if not finished.done():
                        if error:
                            finished.set_exception(error)
                        else:
                            finished.set_result(None)
                loop.call_soon_threadsafe(complete)

            voice.play(source, after=done)
            started = True
            await asyncio.wait_for(finished, timeout=120)
        finally:
            if started and voice and voice.is_connected() and voice.is_playing():
                voice.stop()


class DispatchConnection:
    """Keep the bot in the dispatch channel and reconnect after interruptions."""
    def __init__(self, client, voice_lock):
        self.client = client
        self.voice_lock = voice_lock
        self.task = None

    def start(self):
        self.task = asyncio.create_task(self.run())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self):
        await self.client.wait_until_ready()
        while not self.client.is_closed():
            try:
                guild = self.client.get_guild(MAIN_GUILD)
                if guild is not None and not guild.unavailable:
                    channel = guild.get_channel(VOICE_CHANNEL)
                    if channel is None:
                        channel = await guild.fetch_channel(VOICE_CHANNEL)
                    if not isinstance(channel, discord.VoiceChannel):
                        raise RuntimeError("The 911 dispatch destination is not a voice channel")
                    async with self.voice_lock:
                        voice = guild.voice_client
                        bot_member = getattr(guild, "me", None)
                        # A transport can report connected after Discord has
                        # already removed the bot from voice. Recover it.
                        if voice and voice.is_connected() and bot_member is not None and bot_member.voice is None:
                            await voice.disconnect(force=True)
                            voice = None
                        if voice and voice.is_connected():
                            if (voice.channel is None or voice.channel.id != channel.id) and not voice.is_playing() and not voice.is_paused():
                                await voice.move_to(channel)
                        else:
                            if voice is not None:
                                await voice.disconnect(force=True)
                            await channel.connect(timeout=20, reconnect=False, self_deaf=True)
                            logging.getLogger("discord.client").info("Connected to 911 dispatch voice channel %s", channel.id)
            except Exception:
                log.exception("Could not maintain the 911 dispatch voice connection")
            await asyncio.sleep(20)


async def announce(guild, channel, report, embed, post, voice_lock):
    try:
        await play_report(guild, channel, report, voice_lock)
        log.info("911 voice announcement completed for message %s", post.id)
    except Exception:
        log.exception("Could not read 911 call %s in voice", post.id)
        embed.set_footer(text="Carolina Roleplay | Voice announcement unavailable; see the report above")
        try:
            await post.edit(embed=embed, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            log.exception("Could not update 911 call voice status")


class CallForm(discord.ui.Modal, title="Carolina Roleplay | 911 Call"):
    caller_name = discord.ui.TextInput(label="Your in-game name", max_length=80, placeholder="Roblox username or character name")
    location = discord.ui.TextInput(label="Location or postal", max_length=120, placeholder="Where do you need help?")
    incident = discord.ui.TextInput(label="What are you reporting?", style=discord.TextStyle.paragraph,
                                    max_length=400, placeholder="Describe what is happening.")
    description = discord.ui.TextInput(label="Suspect or vehicle description", style=discord.TextStyle.paragraph,
                                       max_length=250, required=False, placeholder="Optional: names, clothing, vehicle, direction")
    hazards = discord.ui.TextInput(label="Injuries or dangers", style=discord.TextStyle.paragraph,
                                   max_length=200, required=False, placeholder="Optional: injuries, fire, weapons, or other hazards")

    def __init__(self, voice_lock):
        super().__init__(timeout=300)
        self.voice_lock = voice_lock

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        caller_name, location, incident = (str(self.caller_name).strip(), str(self.location).strip(), str(self.incident).strip())
        description, hazards = str(self.description).strip(), str(self.hazards).strip()
        if not all((caller_name, location, incident)):
            await interaction.followup.send("Please fill in your in-game name, location, and what is happening.", ephemeral=True)
            return
        guild = interaction.guild
        if guild is None or guild.id != MAIN_GUILD:
            await interaction.followup.send("Use this command in the Carolina Roleplay server.", ephemeral=True)
            return
        channel = guild.get_channel(VOICE_CHANNEL)
        if channel is None:
            try:
                channel = await guild.fetch_channel(VOICE_CHANNEL)
            except discord.HTTPException:
                log.exception("Could not fetch the 911 voice channel")
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.followup.send("I couldn't find the 911 voice channel. Please notify staff.", ephemeral=True)
            return
        embed = make_report(interaction.user, caller_name, incident, location, description, hazards)
        try:
            post = await channel.send(embed=embed, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            log.exception("Could not post a 911 call in the voice chat")
            await interaction.followup.send("I couldn't submit the call. Please notify staff and check my channel permissions.", ephemeral=True)
            return
        report = spoken_report(interaction.user, caller_name, incident, location, description, hazards)
        task = asyncio.create_task(announce(guild, channel, report, embed, post, self.voice_lock))
        pending = getattr(interaction.client, "emergency_announcements", None)
        if pending is None:
            pending = interaction.client.emergency_announcements = set()
        pending.add(task)
        task.add_done_callback(pending.discard)
        try:
            receipt = embed.copy()
            receipt.title = "Your 911 Call Receipt | Carolina Roleplay"
            await interaction.user.send(embed=receipt, allowed_mentions=NO_PINGS)
            receipt_status = "I also sent you a receipt by DM."
        except discord.HTTPException:
            receipt_status = "I couldn't send your DM receipt; check your Discord DM settings."
        await interaction.followup.send(f"Your 911 call was submitted. A voice announcement is queued for dispatch. {receipt_status}", ephemeral=True)


def command_callback(voice_lock):
    async def call_911(interaction: discord.Interaction):
        if interaction.guild_id != MAIN_GUILD:
            await interaction.response.send_message("Use this command in the Carolina Roleplay server.", ephemeral=True)
            return
        await interaction.response.send_modal(CallForm(voice_lock))
    return call_911


async def register(client, tree, voice_lock):
    command = app_commands.Command(name="911", description="Submit a roleplay 911 emergency call.",
                                   callback=command_callback(voice_lock))
    tree.add_command(command, guild=discord.Object(id=MAIN_GUILD))
    try:
        await client.http.upsert_guild_command(client.application_id, MAIN_GUILD, command.to_dict(tree))
    except discord.HTTPException:
        log.exception("Could not register /911 in the main server")
        return False
    logging.getLogger("discord.client").info("Registered /911 in guild %s", MAIN_GUILD)
    return True
