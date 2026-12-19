"""Slash-command member, presence, and boost summary."""
import logging

import discord

log = logging.getLogger(__name__)
COMMAND_DESCRIPTION = "Show member, online, and boost counts."


def number(value, *, approximate=False):
    if value is None:
        return "Unavailable"
    return ("~" if approximate else "") + f"{value:,}"


def make_embed(guild, fresh, *, has_presence_intent=False):
    member_count = getattr(guild, "member_count", None)
    approximate_members = False
    if member_count is None and fresh is not None:
        member_count = getattr(fresh, "approximate_member_count", None)
        approximate_members = member_count is not None

    online = getattr(fresh, "approximate_presence_count", None) if fresh is not None else None
    approximate_online = online is not None
    if online is None and has_presence_intent and getattr(guild, "chunked", False):
        online = sum(member.status != discord.Status.offline for member in guild.members)

    boosts = getattr(fresh, "premium_subscription_count", None) if fresh is not None else None
    if boosts is None:
        boosts = getattr(guild, "premium_subscription_count", None)
    tier = getattr(fresh, "premium_tier", None) if fresh is not None else None
    if tier is None:
        tier = getattr(guild, "premium_tier", None)
    boost_label = number(boosts)
    if boosts is not None and tier is not None:
        boost_label += f" (Level {tier})"

    embed = discord.Embed()
    icon = getattr(guild, "icon", None)
    if icon:
        embed.set_author(name=guild.name, icon_url=str(icon.url))
    else:
        embed.set_author(name=guild.name)
    embed.add_field(name="Member Count", value=number(member_count, approximate=approximate_members), inline=True)
    embed.add_field(name="Online Members", value=number(online, approximate=approximate_online), inline=True)
    embed.add_field(name="Server Boosts", value=boost_label, inline=True)
    return embed


async def show(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command in the server.", ephemeral=True)
        return
    await interaction.response.defer(thinking=True)
    try:
        fresh = await interaction.client.fetch_guild(guild.id, with_counts=True)
    except discord.HTTPException:
        log.exception("Could not fetch current member counts for %s", guild.id)
        fresh = None
    embed = make_embed(guild, fresh, has_presence_intent=interaction.client.intents.presences)
    await interaction.followup.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


async def register_global(client, tree, old_guild_id):
    """Register one global command without replacing other app commands."""
    command = discord.app_commands.Command(name="membercount", description=COMMAND_DESCRIPTION, callback=show)
    discord.app_commands.guild_only()(command)
    tree.add_command(command)
    try:
        await client.http.upsert_global_command(client.application_id, command.to_dict(tree))
    except discord.HTTPException:
        log.exception("Could not register the global /membercount command")
        return False

    # Remove only the old copy created by this bot, to avoid duplicate entries.
    try:
        commands = await client.http.get_guild_commands(client.application_id, old_guild_id)
        for old in commands:
            if (old.get("type", 1) == 1 and old.get("name") == "membercount"
                    and old.get("description") == COMMAND_DESCRIPTION):
                await client.http.delete_guild_command(client.application_id, old_guild_id, int(old["id"]))
    except discord.HTTPException:
        log.exception("Could not remove the previous server-only /membercount command")
    return True

