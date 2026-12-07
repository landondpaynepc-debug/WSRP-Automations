import io
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

import discord
from aiohttp import web

import moderation
from verification import NEW_MEMBER, VerificationError, VerificationPanel, records, roblox, verification_command

GUILD = 1579407108598669435
DESTINATION = 1579419232490360996
TRANSCRIPTS = 1579420315329765376
WELCOME = 1579409676154576971
MEMBER = NEW_MEMBER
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


MENU_ID = "wsrp:assistance:team:v1"
BUTTON_PREFIX = "wsrp:assistance:open:v2:"
ICONS = {"general": "✉️", "management": "📋", "ownership": "🛡️"}
FOOTER = BANNER.with_name("support-footer.png")


class SupportButton(discord.ui.Button):
    def __init__(self, key):
        super().__init__(style=discord.ButtonStyle.secondary, emoji=ICONS[key],
                         custom_id=BUTTON_PREFIX + key)
        self.team = key

    async def callback(self, interaction):
        if interaction.guild_id == GUILD:
            await interaction.response.send_modal(Request(self.team))


class Assistance(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        card = discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://assistance.webp", description="Wisconsin State Roleplay Assistance")),
            discord.ui.Separator(),
            discord.ui.TextDisplay("**How can we assist you?**\nChoose the team that handles your request. The button beside each team opens a private ticket form."),
        )
        for key, (name, _, description) in TEAMS.items():
            card.add_item(discord.ui.Section(discord.ui.TextDisplay(f"**{name}**\n{description}"),
                                             accessory=SupportButton(key)))
            if key != "ownership":
                card.add_item(discord.ui.Separator())
        card.add_item(discord.ui.TextDisplay("-# A transcript is saved when your ticket closes. Staff may review it for moderation and support quality."))
        card.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://support-footer.png", description="Wisconsin State Roleplay • Member Services")))
        self.add_item(card)


def assistance_files():
    return [discord.File(BANNER), discord.File(FOOTER)]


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
    await message.edit(view=Assistance(), attachments=assistance_files(), allowed_mentions=NO_PINGS)
    logging.getLogger("discord.client").info("WSRP assistance panel refreshed in channel %s", message.channel.id)


class LegacyAssistance(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        menu = discord.ui.Select(custom_id=MENU_ID, options=[discord.SelectOption(label=name, value=key)
                                 for key, (name, _, _) in TEAMS.items()])
        async def select(interaction):
            key = interaction.data["values"][0]
            if interaction.guild_id == GUILD and key in TEAMS:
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
            try:
                card = await ticket_card(interaction.user, name, role, str(self.details))
                await channel.send(view=card, file=discord.File(BANNER, filename="assistance.webp"),
                                   allowed_mentions=discord.AllowedMentions(roles=[role], users=False, everyone=False))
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
    card = discord.ui.LayoutView(timeout=None)
    close = TicketControls().children[0]
    card.add_item(discord.ui.Container(
        discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://assistance.webp", description="Wisconsin State Roleplay Assistance")),
        discord.ui.TextDisplay(f"## {team}\nOpened by {member.mention} · Assigned to {role.mention}"),
        discord.ui.Separator(),
        discord.ui.TextDisplay("### Roblox account\n" + profile_text),
        discord.ui.TextDisplay(f"### Support request\n{discord.utils.escape_markdown(request)}"),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Reply in this channel to follow up. Staff can close the ticket once the request is resolved."),
        discord.ui.ActionRow(close),
    ))
    return card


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
    checked_assistance = False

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

        if guild and not self.checked_assistance:
            self.checked_assistance = True
            for channel in guild.text_channels:
                if not any(word in channel.name.lower() for word in ("assist", "support")) or (channel.topic or "").startswith("wsrp-ticket/"):
                    continue
                try:
                    existing = await find_panel(channel, self.user.id)
                    if existing and panel_version(existing) == 1:
                        await refresh_panel(existing)
                except discord.Forbidden:
                    continue
                except discord.HTTPException:
                    log.exception("Could not refresh assistance channel %s", channel.id)

    async def close(self):
        if self.health_runner is not None:
            await self.health_runner.cleanup()
        await super().close()

    async def setup_hook(self):
        self.add_view(Assistance())
        self.add_view(LegacyAssistance())
        self.add_view(VerificationPanel())
        self.add_view(TicketControls())

    async def on_message(self, message):
        if message.author.bot or not message.guild or message.guild.id != GUILD:
            return
        command = message.content.strip().lower()
        if command and command.split(None, 1)[0] in moderation.COMMANDS:
            await moderation.handle(message, is_staff(message.author, {team[1] for team in TEAMS.values()}))
            return
        if command in (".verify", ".verify lock"):
            await verification_command(message)
            return
        if command != ".assistance":
            return
        if not is_staff(message.author, {team[1] for team in TEAMS.values()}):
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
            await message.channel.send(view=Assistance(), files=assistance_files(), allowed_mentions=NO_PINGS)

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
                                  description="We’re glad you’re here. Use the Verification panel to link your Roblox account and unlock the server. Then review the rules before your first session. If you have a question, choose **General Support** on the Assistance panel.",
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
