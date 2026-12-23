"""Cross-server moderation for Carolina Roleplay."""
import asyncio

import discord

from moderation import UsageError, user_id

SERVER_IDS = (
    ("Carolina Roleplay", 1579407108598669435),
    ("North Carolina Highway Patrol", 1582198931205390358),
    ("Mecklenburg County Sheriff's Office", 1582206046770958488),
    ("Charlotte Mecklenburg Police Department", 1582210213019131966),
    ("Charlotte Fire & Rescue", 1572470914786926602),
    ("NC Department Of Transportation", 1572470237398573170),
    ("Carolina Operations", 1583263987909263362),
    ("Carolina DOJ", 1585166924092805133),
)
MANAGEMENT_ROLES = {1579407244787982388, 1579407241818415246}
GLOBAL_COMMANDS = {"$globalban", "$unglobalban"}
NO_PINGS = discord.AllowedMentions.none()
global_lock = asyncio.Lock()


def permitted(member):
    permissions = member.guild_permissions
    return permissions.administrator or (
        permissions.ban_members and any(role.id in MANAGEMENT_ROLES for role in member.roles)
    )


async def member_if_present(guild, member_id):
    member = guild.get_member(member_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(member_id)
    except discord.NotFound:
        return None


async def apply_to_server(guild, client_user_id, actor_id, target_id, unban, reason):
    if guild is None:
        return "Bot is not in this server."
    bot_member = guild.me
    if bot_member is None or not bot_member.guild_permissions.ban_members:
        return "Bot lacks Ban Members permission."
    if target_id == guild.owner_id or target_id in (client_user_id, actor_id):
        return "Protected account; no action taken."
    target = discord.Object(id=target_id)
    try:
        if unban:
            try:
                await guild.unban(target, reason=reason)
                return "Unbanned."
            except discord.NotFound:
                return "Not banned."
        target_member = await member_if_present(guild, target_id)
        if target_member:
            if target_member.top_role >= bot_member.top_role:
                return "Target's role is above or equal to the bot."
            actor = await member_if_present(guild, actor_id)
            if actor and actor.id != guild.owner_id and target_member.top_role >= actor.top_role:
                return "Target's role is above or equal to the moderator."
        try:
            await guild.fetch_ban(target)
            return "Already banned."
        except discord.NotFound:
            pass
        await guild.ban(target, delete_message_seconds=0, reason=reason)
        return "Banned."
    except discord.Forbidden:
        return "Discord denied permission or role hierarchy."
    except discord.HTTPException:
        return "Discord could not confirm the action."


async def handle(message, client):
    command, *parts = message.content.strip().split(None, 2)
    command = command.lower()
    if not permitted(message.author):
        await message.channel.send(
            "Global moderation requires Administrator, or a Management/Ownership role and Ban Members permission.",
            allowed_mentions=NO_PINGS)
        return
    if len(parts) < 2 or not parts[1].strip():
        await message.channel.send(
            f"Usage: `{command} @user-or-user-id <reason>`", allowed_mentions=NO_PINGS)
        return
    try:
        target_id = user_id(parts[0])
    except UsageError as exc:
        await message.channel.send(str(exc), allowed_mentions=NO_PINGS)
        return
    if target_id in (message.author.id, client.user.id, message.guild.owner_id):
        await message.channel.send("That account cannot be targeted.", allowed_mentions=NO_PINGS)
        return
    audit_reason = f"Global moderation by {message.author.id}: {parts[1].strip()}"[:512]
    unban = command == "$unglobalban"
    results = []
    async with global_lock:
        for name, guild_id in SERVER_IDS:
            guild = client.get_guild(guild_id)
            result = await apply_to_server(guild, client.user.id, message.author.id, target_id, unban, audit_reason)
            results.append(f"**{name}:** {result}")
    action = "Global unban" if unban else "Global ban"
    await message.channel.send(
        f"**{action} results for `{target_id}`**\n" + "\n".join(results),
        allowed_mentions=NO_PINGS)
