import io
import json
import logging
import os
from pathlib import Path

import discord
from aiohttp import web

GUILD = 1579407108598669435
DESTINATION = 1579419232490360996
TRANSCRIPTS = 1579420315329765376
WELCOME = 1579409676154576971
MEMBER = 1579408439187349544
TEAMS = {
    "general": ("General Support", 1579408438579044412, "Server questions, technical issues, and help getting started."),
    "management": ("Management Support", 1579407244787982388, "Staff concerns and requests that need a manager."),
    "ownership": ("Ownership Support", 1579407241818415246, "Confidential matters that need an owner’s attention."),
}
BANNER = Path(__file__).parent / "assets" / "assistance.webp"
NO_PINGS = discord.AllowedMentions.none()
opening = set()
closing = set()
log = logging.getLogger("wsrp")


def is_staff(member, role_ids):
    return member.guild_permissions.administrator or any(r.id in role_ids for r in member.roles)


class Assistance(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        menu = discord.ui.Select(
            custom_id="wsrp:assistance:team:v1", placeholder="Choose a support team",
            options=[discord.SelectOption(label=name, value=key, description=desc)
                     for key, (name, _, desc) in TEAMS.items()],
        )
        async def select(interaction):
            key = interaction.data["values"][0]
            if interaction.guild_id == GUILD and key in TEAMS:
                await interaction.response.send_modal(Request(key))
        menu.callback = select
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://assistance.webp", description="Wisconsin State Roleplay Assistance")),
            discord.ui.TextDisplay("## Member Assistance\nChoose the team that can help with your request. Your description will be shared in a private ticket."),
            discord.ui.Separator(),
            discord.ui.TextDisplay("\n\n".join(f"**{name}**\n{desc}" for name, _, desc in TEAMS.values())),
            discord.ui.ActionRow(menu),
        ))


class Request(discord.ui.Modal):
    details = discord.ui.TextInput(label="How can we help?", style=discord.TextStyle.paragraph,
                                  placeholder="Describe what happened and what you need help with.", max_length=1800)

    def __init__(self, key):
        self.key = key
        super().__init__(title=TEAMS[key][0])

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        name, role_id, _ = TEAMS[self.key]
        marker = f"wsrp-ticket/{interaction.user.id}/{self.key}"
        if marker in opening:
            await interaction.followup.send("Your ticket is being opened.", ephemeral=True)
            return
        opening.add(marker)
        try:
            channels = await guild.fetch_channels()
            existing = next((c for c in channels if getattr(c, "topic", None) == marker), None)
            if existing:
                await interaction.followup.send(f"Continue in your open ticket: {existing.mention}", ephemeral=True)
                return
            target = guild.get_channel(DESTINATION)
            role = guild.get_role(role_id)
            if not isinstance(target, (discord.CategoryChannel, discord.TextChannel)) or role is None:
                await interaction.followup.send("The ticket destination or support role is unavailable. Please contact staff.", ephemeral=True)
                return
            access = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
            channel = await guild.create_text_channel(
                f"{self.key}-{interaction.user.id}",
                category=target if isinstance(target, discord.CategoryChannel) else target.category,
                topic=marker, overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False),
                                          guild.me: access, interaction.user: access, role: access},
                reason=f"{name} request",
            )
            ticket = discord.Embed(title=name, description=str(self.details), color=0x16418A)
            ticket.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
            try:
                await channel.send(f"{role.mention} • Opened by {interaction.user.mention}", embed=ticket,
                                   view=TicketControls(), allowed_mentions=discord.AllowedMentions(roles=[role]))
            except discord.HTTPException:
                await channel.delete(reason="Could not initialize ticket")
                raise
            await interaction.followup.send(f"Your {name} ticket is ready: {channel.mention}", ephemeral=True)
            if isinstance(target, discord.TextChannel):
                try:
                    await target.send(f"**{name}** ticket opened · {channel.mention}", allowed_mentions=NO_PINGS)
                except discord.HTTPException:
                    log.exception("Could not post ticket link for %s", channel.id)
        except discord.HTTPException:
            log.exception("Ticket creation failed")
            await interaction.followup.send("Discord could not finish opening your ticket. Please try again or contact staff.", ephemeral=True)
        finally:
            opening.discard(marker)


def ticket_team(interaction):
    channel = interaction.channel
    if interaction.guild_id == GUILD and isinstance(channel, discord.TextChannel):
        parts = (channel.topic or "").split("/")
        if len(parts) == 3 and parts[0] == "wsrp-ticket" and parts[1].isdigit():
            return TEAMS.get(parts[2])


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
                           text=msg.content, embeds=[e.to_dict() for e in msg.embeds],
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

    @discord.ui.button(label="Close ticket", style=discord.ButtonStyle.secondary, custom_id="wsrp:ticket:close:v1")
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
            if click.channel_id in closing:
                await click.response.send_message("This ticket is already closing.", ephemeral=True)
                return
            closing.add(click.channel_id)
            try:
                await click.response.edit_message(content="Saving the transcript…", view=None)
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


class WSRP(discord.Client):
    health_runner = None

    async def health(self, request):
        ready = self.is_ready() and self.get_guild(GUILD) is not None
        return web.Response(text="ready\n" if ready else "unavailable\n", status=200 if ready else 503)

    async def on_ready(self):
        guild = self.get_guild(GUILD)
        if guild is None:
            log.warning("Discord connected, but the bot cannot see WSRP guild %s", GUILD)
        else:
            logging.getLogger("discord.client").info("WSRP ready in guild %s", guild.id)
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

    async def close(self):
        if self.health_runner is not None:
            await self.health_runner.cleanup()
        await super().close()

    async def setup_hook(self):
        self.add_view(Assistance())
        self.add_view(TicketControls())

    async def on_message(self, message):
        if message.author.bot or not message.guild or message.guild.id != GUILD or message.content.strip().lower() != ".assistance":
            return
        if not is_staff(message.author, {team[1] for team in TEAMS.values()}):
            return
        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound):
            pass
        await message.channel.send(view=Assistance(), file=discord.File(BANNER, filename="assistance.webp"))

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
        channel = member.guild.get_channel(WELCOME)
        if isinstance(channel, discord.TextChannel):
            embed = discord.Embed(title="Welcome to Wisconsin State Roleplay",
                                  description="We’re glad you’re here. Start with the server rules before joining your first session. If you have a question, choose **General Support** on the Assistance panel.",
                                  color=0x16418A)
            embed.set_thumbnail(url=member.display_avatar.url)
            await channel.send(member.mention, embed=embed, allowed_mentions=discord.AllowedMentions(users=[member]))
        else:
            log.error("Welcome channel %s is unavailable", WELCOME)


if __name__ == "__main__":
    intents = discord.Intents.default()
    intents.members = True
    intents.message_content = True
    WSRP(intents=intents, allowed_mentions=NO_PINGS).run(os.environ["DISCORD_TOKEN"])
