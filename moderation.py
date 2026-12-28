import re
from datetime import timedelta

import discord
import text_channel_lock

from verification import LEDGER_TOPIC

# command: required Discord permission, syntax, description
ACTIONS = {
    "$timeout": ("moderate_members", "@member 10m <reason>", "Temporarily restrict a member’s messages and voice activity."),
    "$untimeout": ("moderate_members", "@member <reason>", "Lift an active timeout."),
    "$kick": ("kick_members", "@member <reason>", "Remove a member from the server."),
    "$ban": ("ban_members", "@member <reason>", "Ban a current member and preserve message history."),
    "$unban": ("ban_members", "user_id <reason>", "Allow a banned user to rejoin."),
    "$purge": ("manage_messages", "count", "Clear up to 100 recent messages. Pinned messages and interactive panels are preserved."),
    "$lock": ("manage_channels", "", "Prevent members from sending messages in this channel until it is unlocked."),
    "$unlock": ("manage_channels", "", "Restore this channel's previous message permissions."),
}
COMMANDS = set(ACTIONS) | {"$cmds", "$commands", "$say"}
BAN_COMMANDS = {"$ban", "$unban"}
BAN_ROLES = {1584120232845254666, 1579407244787982388, 1579407241818415246}


def can_use_ban_commands(member):
    return any(role.id in BAN_ROLES for role in member.roles)


class UsageError(Exception):
    pass


def duration(value):
    match = re.fullmatch(r"([1-9][0-9]{0,4})([mhd])", value.lower())
    if match:
        amount, unit = match.groups()
        minutes = int(amount) * {"m": 1, "h": 60, "d": 1440}[unit]
        if minutes <= 28 * 1440:
            return timedelta(minutes=minutes)
    raise UsageError("Use a duration from 1 minute to 28 days, such as `15m`, `2h`, or `7d`.")


def user_id(value):
    match = re.fullmatch(r"(?:<@!?(\d{15,20})>|(\d{15,20}))", value)
    if not match:
        raise UsageError("Mention a member or enter their Discord user ID.")
    return int(match.group(1) or match.group(2))


def permissions(message, member, permission):
    permissions = message.channel.permissions_for(member) if permission in ("manage_messages", "manage_channels") else member.guild_permissions
    return getattr(permissions, permission, False)


def help_panel(message):
    sections = [
        "**$assistance**\nPost or refresh the member assistance panel in this channel.",
        "**$ssu**\nAnnounce that the ER:LC session is starting.",
        "**$ssd**\nAnnounce session shutdown and request the ER:LC server shutdown.",
        "**$ssv** · `$svv`\nStart a session vote. Members can vote using the button.",
        "**$sessioninfo**\nPost or refresh the live session information panel.",
        "**$boost**\nAnnounce that the session needs more players.",
        "**$department**\nPost the Carolina Roleplay department invite links with the departments banner.",
        "**$boutique**\nPost the Carolina Roleplay boutique panel and its coming-soon notice.",
        "**$whitelisted**\nPost the unwhitelisted personnel regulations panel.",
        "**$avora**\nPost the Avora CAD panel and link.",
        "**$giveaway <duration> <winners> <prize>**\nStart a giveaway. Example: `$giveaway 7d 1 10k Robux`.",
        "**$rename <new name>**\nRename the open ticket you are viewing.",
        "**!prio** · `$prio`\nPost the priority request and bypass panel.",
    ]
    for name, (permission, syntax, description) in ACTIONS.items():
        if (name not in BAN_COMMANDS or can_use_ban_commands(message.author)) and permissions(message, message.author, permission):
            sections.append(f"**{name}** · `{syntax}`\n{description}")
    if message.author.guild_permissions.administrator or (message.author.guild_permissions.ban_members and any(role.id in {1579407244787982388, 1579407241818415246} for role in message.author.roles)):
        sections.append("**$globalban** · `@user-or-user-id <reason>`\nBan across Carolina Roleplay and its department servers.")
        sections.append("**$unglobalban** · `user-id <reason>`\nUnban across Carolina Roleplay and its department servers.")
    sections.append("**$say** · `<message>`\nPost a message as the bot in this channel.")
    sections.append("**$verify**\nPost the Roblox verification panel in this channel. Requires Manage Server or Administrator.")
    sections.append("**$verify lock**\nRestrict public channels to verified members. Requires Administrator.")
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay("## Staff Commands\nCarolina Roleplay"),
        discord.ui.Separator(),
        discord.ui.TextDisplay("\n\n".join(sections)),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Session and assistance commands require Carolina Roleplay staff access. Verification commands require Manage Server; $verify lock requires Administrator. Member actions require a reason for the server audit log."),
    ))
    return view

async def execute(message, name, args):
    guild = message.guild
    if name in ("$lock", "$unlock"):
        if args:
            raise UsageError(f"Use `{name}` in the channel you want to {'lock' if name == '$lock' else 'unlock'}.")
        try:
            if name == "$lock":
                await text_channel_lock.lock(message.channel, message.author)
                return "Channel locked. Members can still view it. Staff who locked it can unlock it with `$unlock`."
            await text_channel_lock.unlock(message.channel, message.author)
            return "Channel unlocked; previous message permissions restored."
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        except OSError as exc:
            raise UsageError("I couldn't safely save or restore the channel permissions. Please contact an administrator.") from exc
    if name == "$purge":
        if (getattr(message.channel, "topic", None) or "") == LEDGER_TOPIC:
            raise UsageError("Verification records are protected from bulk deletion.")
        if not re.fullmatch(r"[1-9][0-9]?|100", args):
            raise UsageError("Use `$purge 1` through `$purge 100`.")
        removed = await message.channel.purge(limit=int(args), before=message, check=lambda m: not m.pinned and not m.components,
                                             reason=f"WSRP cleanup by {message.author.id}")
        return f"Cleared {len(removed)} message(s) in this channel."
    parts = args.split(None, 2 if name == "$timeout" else 1)
    if len(parts) != (3 if name == "$timeout" else 2):
        raise UsageError(f"Usage: `{name} {ACTIONS[name][1]}`")
    target_id = user_id(parts[0])
    interval = duration(parts[1]) if name == "$timeout" else None
    reason = f"WSRP moderator {message.author.id}: {parts[-1]}"[:500]
    if name == "$unban":
        await guild.unban(discord.Object(id=target_id), reason=reason)
        return f"Unbanned user `{target_id}`."
    member = guild.get_member(target_id) or await guild.fetch_member(target_id)
    if member.id in (message.author.id, guild.owner_id, guild.me.id):
        raise UsageError("That member cannot be targeted by this command.")
    if message.author.id != guild.owner_id and member.top_role >= message.author.top_role:
        raise UsageError("You can only moderate members below your highest role.")
    if member.top_role >= guild.me.top_role:
        raise UsageError("The bot’s role must be above the target member’s highest role.")
    if name in ("$timeout", "$untimeout") and (member.bot or member.guild_permissions.administrator):
        raise UsageError("Discord prevents timeouts for this account.")
    if name == "$timeout":
        await member.timeout(interval, reason=reason)
        return f"Timed out {member.mention} for {parts[1].lower()}."
    if name == "$untimeout":
        if not member.is_timed_out():
            raise UsageError("This member has no active timeout.")
        await member.timeout(None, reason=reason)
        return f"Removed the timeout for {member.mention}."
    if name == "$kick":
        await member.kick(reason=reason)
        return f"Kicked {member.mention}."
    await guild.ban(member, delete_message_seconds=0, reason=reason)
    return f"Banned {member.mention}."


async def handle(message, staff):
    name, *rest = message.content.strip().split(None, 1)
    name = name.lower()
    try:
        await message.delete()
    except (discord.NotFound, discord.Forbidden):
        pass
    if not staff and not (name in BAN_COMMANDS and can_use_ban_commands(message.author)):
        return
    if name in ("$cmds", "$commands"):
        await message.channel.send(view=help_panel(message), allowed_mentions=discord.AllowedMentions.none())
        return
    if name == "$say":
        body = rest[0] if rest else ""
        if getattr(message.channel, "topic", None) == LEDGER_TOPIC:
            feedback = "Use $say outside the verification records channel."
        elif not body:
            feedback = "Usage: `$say <message>`"
        elif len(body.encode("utf-16-le")) // 2 > 2000:
            feedback = "Keep the message within Discord’s 2,000-character limit."
        else:
            await message.channel.send(body, nonce=message.id, allowed_mentions=discord.AllowedMentions.none())
            return
        await message.channel.send(feedback, delete_after=10, allowed_mentions=discord.AllowedMentions.none())
        return
    permission = ACTIONS[name][0]
    try:
        if name in BAN_COMMANDS and not can_use_ban_commands(message.author):
            raise UsageError("Only the designated Board of Directors, Management, or Ownership roles can use this command.")
        if not permissions(message, message.author, permission):
            raise UsageError(f"You need the **{permission.replace('_', ' ').title()}** permission.")
        if not permissions(message, message.guild.me, permission):
            raise UsageError(f"The bot needs the **{permission.replace('_', ' ').title()}** permission.")
        result = await execute(message, name, rest[0].strip() if rest else "")
    except UsageError as exc:
        result = str(exc)
    except discord.NotFound:
        result = "Discord could not find that member or ban."
    except discord.Forbidden:
        result = "Discord denied this action. Check the bot’s permissions and role position. If a lock was only partly applied, run `$unlock` to restore it."
    except discord.HTTPException:
        result = "Discord could not confirm this action. Check the channel or audit log before retrying."
    await message.channel.send(result, allowed_mentions=discord.AllowedMentions.none(), delete_after=15)
