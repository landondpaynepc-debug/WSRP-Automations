"""Staff-server promotion and infraction announcements."""
import logging
import time
from typing import Optional

import discord
from discord import app_commands

STAFF_GUILD = 1583263987909263362
PROMOTION_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-promotions.webp"
INFRACTION_BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-infraction.webp"
NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger(__name__)


def panel(banner, heading, details, footer):
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.MediaGallery(discord.MediaGalleryItem(banner, description=heading)),
        discord.ui.Separator(),
        discord.ui.TextDisplay(f"## {heading}\n{details}"),
        discord.ui.Separator(),
        discord.ui.TextDisplay(f"-# Carolina Roleplay | {footer}"),
    ))
    return view


def can_manage(interaction):
    return (interaction.guild_id == STAFF_GUILD and isinstance(interaction.user, discord.Member)
            and interaction.user.guild_permissions.manage_roles)


def promotion_problem(guild, actor, member, role):
    if role.is_default() or role.managed:
        return "That role is managed by Discord or an integration and cannot be assigned."
    me = guild.me
    if me is None or not me.guild_permissions.manage_roles or role >= me.top_role:
        return "I can't assign that role. Check my Manage Roles permission and role order."
    if role in member.roles:
        return "That member already has the selected role."
    if actor.id != guild.owner_id:
        if member.id == actor.id:
            return "You can't promote yourself."
        if role >= actor.top_role or member.top_role >= actor.top_role or member.id == guild.owner_id:
            return "You can only promote members and assign roles below your highest role."
    return None


@app_commands.describe(member="Staff member to promote", role="Role to add as their new rank", reason="Reason for the promotion",
                       previous_rank="Their previous rank, if applicable", callsign="Their callsign, if applicable")
async def promote(interaction: discord.Interaction, member: discord.Member, role: discord.Role,
                  reason: app_commands.Range[str, 1, 500], previous_rank: Optional[discord.Role] = None,
                  callsign: Optional[app_commands.Range[str, 1, 50]] = None):
    if not can_manage(interaction):
        await interaction.response.send_message("This command is limited to staff managers in the staff server.", ephemeral=True)
        return
    problem = promotion_problem(interaction.guild, interaction.user, member, role)
    if problem:
        await interaction.response.send_message(problem, ephemeral=True)
        return
    reason = reason.strip()
    if not reason:
        await interaction.response.send_message("Please provide a reason.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        await member.add_roles(role, reason=f"Staff promotion by {interaction.user} ({interaction.user.id}): {reason}"[:512])
    except discord.HTTPException:
        log.exception("Could not assign promotion role")
        await interaction.followup.send("I couldn't add that role. Please check my permissions and role order.", ephemeral=True)
        return
    timestamp = int(time.time())
    details = (f"{member.mention} has been promoted to {role.mention} on <t:{timestamp}:F>.\n\n"
               f"**Previous rank:** {previous_rank.mention if previous_rank else 'Not specified'}\n"
               f"**New rank:** {role.mention}\n"
               f"**Callsign:** {callsign.strip() if callsign and callsign.strip() else 'Not specified'}\n"
               f"**Reason:** {reason}\n\n"
               f"Congratulations, and thank you for serving Carolina Roleplay!\n"
               f"-# Promoted by {interaction.user.mention}")
    try:
        post = await interaction.channel.send(view=panel(PROMOTION_BANNER, "Staff Promotion", details, "Staff Management"), allowed_mentions=NO_PINGS)
    except (discord.HTTPException, ValueError):
        log.exception("Promotion role was assigned but the announcement could not be posted")
        await interaction.followup.send("The role was added, but I couldn't post the announcement. Please check my channel permissions.", ephemeral=True)
        return
    await interaction.followup.send(f"Promotion posted: {post.jump_url}", ephemeral=True)


@app_commands.describe(member="Staff member receiving the infraction", action="Type of infraction, such as Warning or Termination",
                       reason="Reason for the infraction")
async def infract(interaction: discord.Interaction, member: discord.Member,
                  action: app_commands.Range[str, 1, 80], reason: app_commands.Range[str, 1, 500]):
    if not can_manage(interaction):
        await interaction.response.send_message("This command is limited to staff managers in the staff server.", ephemeral=True)
        return
    actor, guild = interaction.user, interaction.guild
    if actor.id != guild.owner_id and (member.id == actor.id or member.id == guild.owner_id or member.top_role >= actor.top_role):
        await interaction.response.send_message("You can only issue infractions to members below your highest role.", ephemeral=True)
        return
    action, reason = action.strip(), reason.strip()
    if not action or not reason:
        await interaction.response.send_message("Please provide an infraction type and reason.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    details = (f"{member.mention} received a **{discord.utils.escape_markdown(action)}** on <t:{int(time.time())}:F>.\n\n"
               f"**Reason:** {reason}\n\n"
               "For questions about this action, please contact staff management.\n"
               f"-# Issued by {actor.mention}")
    try:
        post = await interaction.channel.send(view=panel(INFRACTION_BANNER, "Staff Infraction", details, "Staff Management"), allowed_mentions=NO_PINGS)
    except (discord.HTTPException, ValueError):
        log.exception("Could not post staff infraction")
        await interaction.followup.send("I couldn't post the infraction. Please check my channel permissions.", ephemeral=True)
        return
    await interaction.followup.send(f"Infraction posted: {post.jump_url}", ephemeral=True)


async def register(client, tree):
    for name, description, callback in (
        ("promote", "Promote a staff member and add their new role.", promote),
        ("infract", "Post a staff infraction announcement.", infract),
    ):
        command = app_commands.Command(name=name, description=description, callback=callback)
        app_commands.default_permissions(manage_roles=True)(command)
        tree.add_command(command, guild=discord.Object(id=STAFF_GUILD))
        try:
            await client.http.upsert_guild_command(client.application_id, STAFF_GUILD, command.to_dict(tree))
        except discord.HTTPException:
            log.exception("Could not register /%s in the staff server", name)

