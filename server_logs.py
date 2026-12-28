"""Log Carolina Roleplay server activity without sending mention notifications."""
import asyncio
from datetime import datetime, timezone
import logging

import discord

GUILD_ID = 1579407108598669435
LOG_CHANNEL_ID = 1584372743149981726
NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger("discord.client")
ENABLED_EVENTS = {
    "message", "raw_message_delete", "raw_message_edit", "raw_bulk_message_delete",
    "member_join", "raw_member_remove", "member_update", "member_ban", "member_unban",
    "voice_state_update", "interaction", "guild_channel_create", "guild_channel_delete",
    "guild_channel_update", "guild_role_create", "guild_role_delete", "guild_role_update",
    "guild_emojis_update",
}


def user(value):
    identifier = value if isinstance(value, int) else getattr(value, "id", None)
    return f"<@{identifier}> (`{identifier}`)" if identifier else "Unknown user"


def channel(value):
    identifier = value if isinstance(value, int) else getattr(value, "id", None)
    return f"<#{identifier}> (`{identifier}`)" if identifier else "Unknown channel"


def target(value):
    mention = getattr(value, "mention", None)
    identifier = getattr(value, "id", None)
    return f"{mention} (`{identifier}`)" if mention and identifier else text(value, 200)


def text(value, limit=1500):
    if value is None:
        return "Unavailable"
    result = str(value)
    return result[:limit] + ("…" if len(result) > limit else "")


def files(attachments):
    return "\n".join(f"• {text(getattr(item, 'filename', 'Attachment'), 150)}: {getattr(item, 'url', '')}"
                     for item in attachments[:10]) or "None"


def rich_embeds(embeds):
    output = []
    for embed in embeds[:5]:
        if isinstance(embed, dict):
            title, description = embed.get("title"), embed.get("description")
        else:
            title, description = getattr(embed, "title", None), getattr(embed, "description", None)
        output.append(f"• {text(title or 'Embed', 150)}: {text(description or '', 350)}")
    return "\n".join(output) or "None"


def member_changes(before, after):
    changes = []
    old_roles = {role.id: role for role in before.roles}
    new_roles = {role.id: role for role in after.roles}
    for role_id in new_roles.keys() - old_roles.keys():
        changes.append(f"Role added: <@&{role_id}> (`{role_id}`)")
    for role_id in old_roles.keys() - new_roles.keys():
        changes.append(f"Role removed: <@&{role_id}> (`{role_id}`)")
    for label, attr in (("Nickname", "nick"), ("Timeout until", "timed_out_until"),
                        ("Pending", "pending"), ("Server avatar", "guild_avatar")):
        old, new = getattr(before, attr, None), getattr(after, attr, None)
        if old != new:
            changes.append(f"{label}: {text(old, 150)} → {text(new, 150)}")
    return "\n".join(changes)


def changes(before, after, names):
    result = []
    for label, attr in names:
        old, new = getattr(before, attr, None), getattr(after, attr, None)
        if old != new:
            result.append(f"**{label}:** {text(old, 180)} → {text(new, 180)}")
    return "\n".join(result)


def emoji_records(guild, before, after):
    if guild.id != GUILD_ID:
        return []
    old = {emoji.id: emoji for emoji in before}
    new = {emoji.id: emoji for emoji in after}
    records = []
    for emoji_id in sorted(new.keys() - old.keys()):
        emoji = new[emoji_id]
        records.append(("Emoji created", f"**Emoji:** {text(emoji, 150)} (`{emoji_id}`)"))
    for emoji_id in sorted(old.keys() - new.keys()):
        emoji = old[emoji_id]
        records.append(("Emoji deleted", f"**Name:** {text(emoji.name, 150)} (`{emoji_id}`)"))
    for emoji_id in sorted(old.keys() & new.keys()):
        before_emoji, after_emoji = old[emoji_id], new[emoji_id]
        detail = changes(before_emoji, after_emoji, (("Name", "name"), ("Available", "available"),
                          ("Roles", "roles"), ("Animated", "animated")))
        if detail:
            records.append(("Emoji updated", f"**Emoji:** {text(after_emoji, 150)} (`{emoji_id}`)\n{detail}"))
    return records


def render(event, args, client_user_id):
    """Return a log record for known guild events, excluding other servers and DMs."""
    if event not in ENABLED_EVENTS:
        return None
    if event == "message":
        message = args[0]
        if getattr(getattr(message, "guild", None), "id", None) != GUILD_ID:
            return None
        content = (message.content or "").strip()
        if getattr(message.author, "bot", False) or not (content.startswith("$") or content.lower().split(None, 1)[:1] == ["!prio"]):
            return None
        body = (f"**User:** {user(message.author)}\n**Channel:** {channel(message.channel)}\n"
                f"**Command:** {text(message.content, 1500)}\n"
                f"[Jump to message]({message.jump_url})")
        return "Command used", body

    if event in {"raw_message_delete", "raw_message_edit", "raw_bulk_message_delete"}:
        raw = args[0]
        if raw.guild_id != GUILD_ID:
            return None
        if event == "raw_bulk_message_delete":
            return "Messages bulk deleted", f"**Channel:** {channel(raw.channel_id)}\n**Count:** {len(raw.message_ids)}\n**Message IDs:** {text(', '.join(map(str, raw.message_ids)), 1200)}"
        cached = getattr(raw, "cached_message", None)
        data = getattr(raw, "data", None) or {}
        # Do not create recursive records when the bot's own log posts are deleted.
        author_id = getattr(getattr(cached, "author", None), "id", None)
        if not author_id and isinstance(data.get("author"), dict):
            raw_author_id = data["author"].get("id")
            author_id = int(raw_author_id) if str(raw_author_id).isdigit() else None
        if raw.channel_id == LOG_CHANNEL_ID and author_id == client_user_id:
            return None
        heading = "Message deleted" if event == "raw_message_delete" else "Message edited"
        body = (f"**User:** {user(author_id)}\n**Channel:** {channel(raw.channel_id)}\n"
                f"**Message ID:** `{raw.message_id}`\n"
                f"**Before:** {text(getattr(cached, 'content', None))}\n"
                f"**Attachments before:** {files(getattr(cached, 'attachments', []))}")
        if event == "raw_message_edit":
            body += f"\n**After:** {text(data.get('content', '[Content unchanged or unavailable]'))}\n**Embeds after:** {rich_embeds(data.get('embeds', []))}"
        return heading, body

    if event.startswith("raw_reaction_"):
        raw = args[0]
        if raw.guild_id != GUILD_ID:
            return None
        label = event.removeprefix("raw_").replace("_", " ").title()
        return label, (f"**User:** {user(getattr(raw, 'user_id', None))}\n**Channel:** {channel(raw.channel_id)}\n"
                       f"**Message ID:** `{raw.message_id}`\n**Emoji:** {text(getattr(raw, 'emoji', None), 150)}")

    if event == "raw_typing":
        raw = args[0]
        if raw.guild_id != GUILD_ID or (raw.channel_id == LOG_CHANNEL_ID and raw.user_id == client_user_id):
            return None
        return "Typing", f"**User:** {user(raw.user_id)}\n**Channel:** {channel(raw.channel_id)}"

    if event in {"member_join", "raw_member_remove"}:
        member = args[0]
        guild_id = getattr(getattr(member, "guild", None), "id", None) or getattr(member, "guild_id", None)
        if guild_id != GUILD_ID:
            return None
        subject = getattr(member, "user", member)
        return ("Member joined" if event == "member_join" else "Member left or was removed"), f"**User:** {user(subject)}"

    if event == "member_update":
        before, after = args
        if after.guild.id != GUILD_ID:
            return None
        detail = member_changes(before, after)
        return ("Member updated", f"**User:** {user(after)}\n{detail}") if detail else None

    if event == "presence_update":
        before, after = args
        if after.guild.id != GUILD_ID:
            return None
        detail = changes(before, after, (("Status", "status"), ("Activities", "activities")))
        return ("Presence updated", f"**User:** {user(after)}\n{detail}") if detail else None

    if event == "user_update":
        before, after = args
        detail = changes(before, after, (("Username", "name"), ("Display name", "global_name"),
                                         ("Avatar", "avatar"), ("Banner", "banner")))
        return ("User updated", f"**User:** {user(after)}\n{detail}") if detail else None

    if event == "guild_update":
        before, after = args
        if after.id != GUILD_ID:
            return None
        detail = changes(before, after, (("Name", "name"), ("Description", "description"),
                         ("Verification level", "verification_level"), ("Explicit content filter", "explicit_content_filter"),
                         ("AFK channel", "afk_channel"), ("System channel", "system_channel")))
        return ("Server updated", detail or "Server settings changed.")

    if event == "voice_state_update":
        member, before, after = args
        if member.guild.id != GUILD_ID:
            return None
        if before.channel == after.channel:
            return None
        title = "Voice channel switched" if before.channel and after.channel else (
            "Voice channel joined" if after.channel else "Voice channel left")
        return title, (f"**User:** {user(member)}\n**Before:** {channel(before.channel)}\n"
                       f"**After:** {channel(after.channel)}")

    if event in {"member_ban", "member_unban"}:
        guild, member = args
        if guild.id != GUILD_ID:
            return None
        return ("Member banned" if event == "member_ban" else "Member unbanned"), f"**User:** {user(member)}"

    if event == "audit_log_entry_create":
        entry = args[0]
        if entry.guild.id != GUILD_ID:
            return None
        differences = []
        for side, diff in (("Before", entry.before), ("After", entry.after)):
            for key, value in diff:
                differences.append(f"**{side} {key}:** {text(value, 180)}")
        detail = "\n".join(differences[:12]) or "No details supplied by Discord."
        return ("Audit: " + text(entry.action.name.replace("_", " ").title(), 150),
                f"**User:** {user(entry.user)}\n**Target:** {target(entry.target)}\n"
                f"**Reason:** {text(entry.reason, 300)}\n{detail}")

    if event == "interaction":
        interaction = args[0]
        if interaction.guild_id != GUILD_ID or interaction.type != discord.InteractionType.application_command:
            return None
        data = interaction.data or {}
        info = data.get("name") or data.get("custom_id") or str(interaction.type)
        return ("Command used", f"**User:** {user(interaction.user)}\n**Channel:** {channel(interaction.channel_id)}\n"
                f"**Command:** /{text(info, 300)}\n**Options:** {text(data.get('options') or 'None', 1200)}")

    if event in {"guild_channel_create", "guild_channel_delete", "guild_channel_update",
                 "thread_create", "thread_delete", "thread_update",
                 "guild_role_create", "guild_role_delete", "guild_role_update",
                 "scheduled_event_create", "scheduled_event_delete", "scheduled_event_update",
                 "stage_instance_create", "stage_instance_delete", "stage_instance_update",
                 "soundboard_sound_create", "soundboard_sound_delete", "soundboard_sound_update",
                 "integration_create", "integration_update", "automod_rule_create",
                 "automod_rule_update", "automod_rule_delete"}:
        obj = args[-1]
        guild_id = getattr(getattr(obj, "guild", None), "id", None) or getattr(obj, "guild_id", None)
        if guild_id != GUILD_ID:
            return None
        detail = changes(args[0], obj, (("Name", "name"), ("Topic", "topic"), ("Position", "position"),
                         ("Permissions", "permissions"), ("Overrides", "overwrites"), ("Category", "category"),
                         ("Color", "colour"), ("Displayed separately", "hoist"), ("Mentionable", "mentionable"),
                         ("Locked", "locked"), ("Archived", "archived"), ("Enabled", "enabled"),
                         ("Status", "status"), ("Description", "description"))) if len(args) == 2 else ""
        return event.replace("_", " ").title(), f"**Object:** {text(obj, 250)} (`{getattr(obj, 'id', 'unknown')}`)\n{detail}"

    if event in {"guild_emojis_update", "guild_stickers_update"}:
        guild, before, after = args
        if guild.id != GUILD_ID:
            return None
        return event.replace("_", " ").title(), f"**Before:** {text(', '.join(map(str, before)), 1200)}\n**After:** {text(', '.join(map(str, after)), 1200)}"

    if event in {"invite_create", "invite_delete"}:
        invite = args[0]
        if getattr(getattr(invite, "guild", None), "id", None) != GUILD_ID:
            return None
        return event.replace("_", " ").title(), (f"**User:** {user(getattr(invite, 'inviter', None))}\n"
            f"**Channel:** {channel(getattr(invite, 'channel', None))}\n**Invite:** {text(invite, 300)}")

    if event in {"scheduled_event_user_add", "scheduled_event_user_remove"}:
        scheduled, member = args
        if scheduled.guild_id != GUILD_ID:
            return None
        return event.replace("_", " ").title(), f"**User:** {user(member)}\n**Event:** {text(scheduled, 200)}"

    if event in {"guild_channel_pins_update", "webhooks_update"}:
        location = args[0]
        if getattr(getattr(location, "guild", None), "id", None) != GUILD_ID:
            return None
        return event.replace("_", " ").title(), f"**Channel:** {channel(location)}"

    if event == "guild_integrations_update":
        return ("Server integrations updated", "The server's integrations changed.") if args[0].id == GUILD_ID else None

    if event == "voice_channel_effect":
        effect = args[0]
        if getattr(getattr(effect.channel, "guild", None), "id", None) != GUILD_ID:
            return None
        return ("Voice channel effect", f"**User:** {user(effect.user)}\n**Channel:** {channel(effect.channel)}\n"
                f"**Emoji:** {text(effect.emoji)}\n**Sound:** {text(effect.sound)}")

    if event == "thread_member_join":
        member = args[0]
        if getattr(getattr(member.parent, "guild", None), "id", None) != GUILD_ID:
            return None
        return "Thread member joined", f"**User:** {user(member.id)}\n**Thread:** {channel(member.thread_id)}"

    if event == "raw_thread_member_remove":
        raw = args[0]
        if raw.guild_id != GUILD_ID:
            return None
        removed = [user(int(member_id)) for member_id in raw.data.get("removed_member_ids", [])]
        return "Thread members removed", f"**Users:** {', '.join(removed) or 'Unavailable'}\n**Thread:** {channel(raw.thread_id)}"

    if event == "raw_app_command_permissions_update":
        raw = args[0]
        if raw.guild.id != GUILD_ID:
            return None
        return "App command permissions updated", f"**Command ID:** `{raw.target_id}`\n**Permissions:** {text(raw.permissions)}"

    if event in {"raw_thread_update", "raw_thread_delete", "raw_integration_delete"}:
        raw = args[0]
        if raw.guild_id != GUILD_ID or getattr(raw, "thread", None) is not None:
            return None
        identifier = getattr(raw, "thread_id", None) or getattr(raw, "integration_id", None)
        return event.removeprefix("raw_").replace("_", " ").title(), f"**ID:** `{identifier}`"

    if event in {"raw_poll_vote_add", "raw_poll_vote_remove"}:
        raw = args[0]
        if raw.guild_id != GUILD_ID:
            return None
        return event.replace("_", " ").title(), (f"**User:** {user(raw.user_id)}\n**Channel:** {channel(raw.channel_id)}\n"
                f"**Message ID:** `{raw.message_id}`\n**Answer ID:** `{raw.answer_id}`")

    if event == "automod_action":
        action = args[0]
        if action.guild_id != GUILD_ID:
            return None
        return ("AutoMod action", f"**User:** {user(action.user_id)}\n**Channel:** {channel(action.channel_id)}\n"
                f"**Rule:** {text(action.rule_id)}\n**Content:** {text(action.content)}")

    return None


class ServerLogger:
    def __init__(self, client):
        self.client = client
        self.queue = asyncio.Queue(maxsize=10000)
        self.task = None
        self.stopped = False
        self.confirmed = False

    def start(self):
        self.task = asyncio.create_task(self.run())
        self.queue.put_nowait(discord.Embed(title="Server logging started",
            description="Server events will appear here without notification pings.", timestamp=datetime.now(timezone.utc)))

    def capture(self, event, *args):
        if self.stopped:
            return
        try:
            if event == "guild_emojis_update":
                records = emoji_records(*args)
            else:
                record = render(event, args, getattr(self.client.user, "id", None))
                records = [record] if record else []
            if not records:
                return
            for title, body in records:
                embed = discord.Embed(title=text(title, 256), description=text(body, 3500),
                                      timestamp=datetime.now(timezone.utc))
                self.queue.put_nowait(embed)
            if event == "raw_bulk_message_delete":
                for message in getattr(args[0], "cached_messages", []):
                    if message.channel.id == LOG_CHANNEL_ID and message.author.id == getattr(self.client.user, "id", None):
                        continue
                    detail = (f"**User:** {user(message.author)}\n**Channel:** {channel(message.channel)}\n"
                              f"**Message ID:** `{message.id}`\n**Message:** {text(message.content or '[No text]')}\n"
                              f"**Attachments:** {files(message.attachments)}\n**Embeds:** {rich_embeds(message.embeds)}")
                    self.queue.put_nowait(discord.Embed(title="Bulk deleted message", description=text(detail, 3500),
                                                       timestamp=datetime.now(timezone.utc)))
        except asyncio.QueueFull:
            log.error("Discord log queue is full; an event could not be logged")
        except Exception:
            log.exception("Could not capture Discord event %s", event)

    async def run(self):
        await self.client.wait_until_ready()
        guild = self.client.get_guild(GUILD_ID)
        audit_enabled = bool(guild and guild.me and guild.me.guild_permissions.view_audit_log)
        log.info("Server event logging ready in %s; View Audit Log: %s, Message Content: %s, Presence: %s",
                 LOG_CHANNEL_ID, audit_enabled, self.client.intents.message_content, self.client.intents.presences)
        while True:
            first = await self.queue.get()
            batch = [first]
            total = len(first)
            while len(batch) < 10 and not self.queue.empty():
                candidate = self.queue.get_nowait()
                if total + len(candidate) > 5500:
                    self.queue.task_done()
                    self.queue.put_nowait(candidate)
                    break
                batch.append(candidate)
                total += len(candidate)
            while True:
                try:
                    destination = self.client.get_channel(LOG_CHANNEL_ID)
                    if destination is None:
                        destination = await self.client.fetch_channel(LOG_CHANNEL_ID)
                    if getattr(getattr(destination, "guild", None), "id", None) != GUILD_ID:
                        raise ValueError("Discord log destination is not in the expected server")
                    await destination.send(embeds=batch, allowed_mentions=NO_PINGS)
                    if not self.confirmed:
                        log.info("Discord event logging successfully delivered to %s", LOG_CHANNEL_ID)
                        self.confirmed = True
                    break
                except (discord.HTTPException, ValueError):
                    log.exception("Could not send Discord event logs to %s; retrying", LOG_CHANNEL_ID)
                    await asyncio.sleep(30)
            for _ in batch:
                self.queue.task_done()

    async def stop(self):
        self.stopped = True
        if self.task:
            try:
                await asyncio.wait_for(self.queue.join(), timeout=5)
            except asyncio.TimeoutError:
                log.warning("Some Discord logs remained unsent during shutdown")
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
