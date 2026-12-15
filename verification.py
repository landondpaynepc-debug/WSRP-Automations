import asyncio
import io
import json
import logging
import secrets

import aiohttp
import discord

VERIFIED = 1579408439187349544
NEW_MEMBER = 1579424549923987496
TRANSCRIPTS = 1579420315329765376
BANNER = "https://cdn.discordapp.com/attachments/1579408311378509838/1579674134365995129/Verification.png"
LEDGER_TOPIC = "WSRP verification records v1"
log = logging.getLogger("discord.client")
records_lock = asyncio.Lock()
channel_lock = asyncio.Lock()


banner_bytes = {}
banner_lock = asyncio.Lock()


ARTWORK_SOURCES = {
    "1579674134365995129": "https://cdn.discordapp.com/attachments/1579408311378509838/1579674134365995129/Verification.png?ex=6b18b1ae&is=6b17602e&hm=8c127e27ba1a39ba873fe04b713ca7d551804f5748326ed61980bc70ab90b27f",
    "1579673328975876126": "https://cdn.discordapp.com/attachments/1579408311378509838/1579673328975876126/SSU.png?ex=6b18b0ee&is=6b175f6e&hm=86f8a041f7ff934035907af548a153f2c7753b4b8408991d5be11d665261cb0b",
    "1579673328501653654": "https://cdn.discordapp.com/attachments/1579408311378509838/1579673328501653654/SSD.png?ex=6b18b0ee&is=6b175f6e&hm=7d70dc2650928a5c0d17c377e75be6b7fc5d4131ae0010982382545c771c52de",
    "1579673327952470036": "https://cdn.discordapp.com/attachments/1579408311378509838/1579673327952470036/SESSION_VOTE.png?ex=6b18b0ee&is=6b175f6e&hm=366734d5cc668dd98922eafedc0b93b8dccc54c6a0601c594dbacf1b151c6b8c",
    "1579673327390425108": "https://cdn.discordapp.com/attachments/1579408311378509838/1579673327390425108/Session_info_WSRP.png?ex=6b18b0ee&is=6b175f6e&hm=c7d5f7ef43e1dc2751351db67fdac2bea7275470df7ae67469aa09b713bb2094",
    "1579673326907826236": "https://cdn.discordapp.com/attachments/1579408311378509838/1579673326907826236/Assistance.png?ex=6b18b0ee&is=6b175f6e&hm=3608a657d57199fa979aaa458777c769cac2f826b4d5267e504ccc8dedefc07d"
}
ARCHIVE_MARKER = "WSRP panel artwork · 1579674134365995129"
archive_checked = False


async def load_banner_archive(guild):
    global archive_checked
    if archive_checked:
        return
    ledger = discord.utils.get(guild.text_channels, topic=LEDGER_TOPIC)
    archived = None
    if ledger and not ledger.permissions_for(guild.default_role).view_channel:
        async for post in ledger.history(limit=None):
            if post.author.id == guild.me.id and post.content == ARCHIVE_MARKER:
                archived = post
                for asset in post.attachments:
                    key = asset.filename.removesuffix(".png")
                    if key in ARTWORK_SOURCES:
                        banner_bytes[key] = await asset.read()
                break
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as client:
        for key, url in ARTWORK_SOURCES.items():
            if key in banner_bytes:
                continue
            try:
                async with client.get(url, allow_redirects=False) as response:
                    if response.status != 200:
                        log.warning("Banner %s download returned HTTP %s", key, response.status)
                        continue
                    data = await response.read()
                    if data.startswith(b"\x89PNG\r\n\x1a\n"):
                        banner_bytes[key] = data
            except (aiohttp.ClientError, TimeoutError):
                log.warning("Could not download banner %s", key)
    if ledger and not archived and len(banner_bytes) == len(ARTWORK_SOURCES) and not ledger.permissions_for(guild.default_role).view_channel:
        await ledger.send(ARCHIVE_MARKER, files=[discord.File(io.BytesIO(banner_bytes[key]), filename=key + ".png")
                                                for key in ARTWORK_SOURCES], allowed_mentions=discord.AllowedMentions.none())
    archive_checked = True
    log.info("Loaded %s of %s WSRP banner originals", len(banner_bytes), len(ARTWORK_SOURCES))


async def deliver_panel(target, *, view, **kwargs):
    editing = isinstance(target, discord.Message)
    gallery = next(item for item in view.walk_children() if isinstance(item, discord.ui.MediaGallery))
    art = gallery.items[0]
    url = str(art.media.url)
    channel_id, asset_id, _ = url.split("?")[0].rsplit("/", 3)[1:]
    filename = f"wsrp-{asset_id}.png"
    attachment = next((a for a in target.attachments if a.filename == filename), None) if editing else None
    if attachment is None:
        async with banner_lock:
            try:
                await load_banner_archive(target.guild)
            except discord.HTTPException:
                log.warning("Could not access the WSRP artwork archive")
            if asset_id not in banner_bytes:
                source = target.guild.get_channel(int(channel_id))
                if source:
                    try:
                        async for post in source.history(limit=32, around=discord.Object(id=int(asset_id))):
                            original = next((a for a in post.attachments if str(a.id) == asset_id), None)
                            if original:
                                banner_bytes[asset_id] = await original.read()
                                break
                    except discord.HTTPException:
                        log.warning("Could not read source artwork %s", asset_id)
            if asset_id in banner_bytes:
                attachment = discord.File(io.BytesIO(banner_bytes[asset_id]), filename=filename)
    if attachment:
        gallery.items = [discord.MediaGalleryItem("attachment://" + filename, description=art.description)]
    if editing:
        return await target.edit(view=view, attachments=[attachment] if attachment else [], **kwargs)
    if attachment:
        kwargs["file"] = attachment
    return await target.send(view=view, **kwargs)


class VerificationError(Exception):
    pass


async def roblox(method, path, **kwargs):
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
            async with session.request(method, "https://users.roblox.com" + path, **kwargs) as response:
                if response.status == 404:
                    raise VerificationError("That Roblox account could not be found.")
                response.raise_for_status()
                return await response.json()
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise VerificationError("Roblox is temporarily unavailable. Please try again shortly.") from exc


class Records:
    def __init__(self):
        self.channel = None
        self.accounts = {}
        self.owners = {}
        self.panel = None

    async def load(self, guild):
        if self.channel and guild.get_channel(self.channel.id):
            return
        channel = discord.utils.get(guild.text_channels, topic=LEDGER_TOPIC)
        if channel is None:
            channel = await guild.create_text_channel("wsrp-verification-records", topic=LEDGER_TOPIC,
                overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False),
                            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)},
                reason="Store verified account links across bot restarts")
        if channel.permissions_for(guild.default_role).view_channel:
            raise VerificationError("Staff must restrict access to the verification records channel.")
        accounts, owners, panel = {}, {}, None
        async for message in channel.history(limit=None, oldest_first=True):
            if message.author.id != guild.me.id:
                continue
            try:
                row = json.loads(message.content)
            except json.JSONDecodeError:
                continue
            if "panel" in row:
                panel = row["panel"]
            else:
                accounts[row["discord"]] = row
                owners[row["id"]] = row["discord"]
        self.channel, self.accounts, self.owners, self.panel = channel, accounts, owners, panel

    async def account(self, member):
        async with records_lock:
            await self.load(member.guild)
            return self.accounts.get(member.id)

    async def link(self, member, profile):
        async with records_lock:
            await self.load(member.guild)
            old = self.accounts.get(member.id)
            if self.owners.get(profile["id"], member.id) != member.id or (old and old["id"] != profile["id"]):
                raise VerificationError("An account in this request already has a different verified link. Contact Ownership Support.")
            row = {k: profile[k] for k in ("id", "name", "displayName", "created")}
            row["discord"] = member.id
            if old != row:
                await self.channel.send(json.dumps(row))
                self.accounts[member.id] = row
                self.owners[row["id"]] = member.id

    async def set_panel(self, guild, channel_id):
        async with records_lock:
            await self.load(guild)
            await self.channel.send(json.dumps({"panel": channel_id}))
            self.panel = channel_id


records = Records()


class ConfirmProfile(discord.ui.View):
    def __init__(self, member_id, roblox_id, code):
        super().__init__(timeout=600)
        self.member_id, self.roblox_id, self.code = member_id, roblox_id, code
        self.busy = False

    @discord.ui.button(label="Check my profile", style=discord.ButtonStyle.primary)
    async def confirm(self, interaction, button):
        if interaction.user.id != self.member_id or self.busy:
            return await interaction.response.send_message("A check is already in progress or this request belongs to another member.", ephemeral=True)
        self.busy = True
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            profile = await roblox("GET", f"/v1/users/{self.roblox_id}")
            if self.code not in profile.get("description", ""):
                raise VerificationError("The verification code isn’t visible in your Roblox About yet. Save the change and check again.")
            member = interaction.user
            guild = member.guild
            verified, pending = guild.get_role(VERIFIED), guild.get_role(NEW_MEMBER)
            if not verified or not pending:
                raise VerificationError("Staff must restore the configured verification roles before you can finish.")
            await records.link(member, profile)
            # Individual role updates preserve changes made by other staff or bots.
            # Discord does not allow any bot to rename the server owner.
            can_rename = member.id != guild.owner_id
            if can_rename and member.nick != profile["name"]:
                await member.edit(nick=profile["name"], reason="Verified Roblox username")
            await member.add_roles(verified, reason="Verified Roblox account")
            await member.remove_roles(pending, reason="Verified Roblox account")
            await interaction.edit_original_response(view=None, content=f"Verified as **{discord.utils.escape_markdown(profile['name'])}**. You can remove the code from your Roblox profile.")
            self.stop()
            if not can_rename:
                await interaction.followup.send("Discord reserves the server owner’s nickname for the owner to change.", ephemeral=True)
        except VerificationError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except discord.HTTPException:
            log.exception("Could not finish Roblox verification for %s", interaction.user.id)
            await interaction.followup.send("Discord could not finish updating your membership. Ask staff to check Manage Nicknames, Manage Roles, and the bot’s role position, then retry.", ephemeral=True)
        finally:
            self.busy = False


class Username(discord.ui.Modal, title="Verify your Roblox account"):
    username = discord.ui.TextInput(label="Roblox username", placeholder="Enter your account username", min_length=2, max_length=20)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await roblox("POST", "/v1/usernames/users", json={"usernames": [self.username.value.strip()], "excludeBannedUsers": True})
            if not result["data"]:
                raise VerificationError("We couldn’t find that username. Check the spelling on your Roblox profile.")
            account = result["data"][0]
            code = "WSRP-" + secrets.token_hex(12)
            await interaction.followup.send(f"**Verify @{account['name']}**\nAdd this temporary code to the **About** section of [your Roblox profile](https://www.roblox.com/users/{account['id']}/profile), save it, then select **Check my profile** within 10 minutes.\n\n`{code}`",
                view=ConfirmProfile(interaction.user.id, account["id"], code), ephemeral=True)
        except VerificationError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)


class VerificationPanel(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        button = discord.ui.Button(label="Verify Roblox account", custom_id="wsrp:verify:v1", style=discord.ButtonStyle.primary)
        async def start(interaction):
            await interaction.response.send_modal(Username())
        button.callback = start
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Wisconsin State Roleplay verification")),
            discord.ui.TextDisplay("## Roblox Verification\nLink your Roblox account to unlock the community channels. Your server nickname will match your Roblox username so staff and other players can recognize you in-game."),
            discord.ui.Separator(),
            discord.ui.TextDisplay("You’ll confirm ownership with a temporary code in your Roblox profile. You can remove it once verification is complete."),
            discord.ui.ActionRow(button)))


async def lock_channels(message):
    guild = message.guild
    verified = guild.get_role(VERIFIED)
    pending = guild.get_role(NEW_MEMBER)
    async with records_lock:
        await records.load(guild)
        panel = guild.get_channel(records.panel)
    if not verified or not pending or not isinstance(panel, discord.TextChannel):
        return await message.channel.send("Post the verification panel with `.verify` and check both role IDs before locking channels.")
    if channel_lock.locked():
        return await message.channel.send("A verification lock is already in progress.")
    if not isinstance(message.channel, discord.TextChannel):
        return await message.channel.send("Run `$verify lock` in a regular text channel so that channel can be excluded.")
    excluded = message.channel
    excluded_overwrites = excluded.overwrites
    async with channel_lock:
        # Keep the verification entrance accessible unless it is the command channel.
        if panel.id != excluded.id:
            entry = panel.overwrites
            for target in (pending, verified, guild.me):
                overwrite = panel.overwrites_for(target)
                overwrite.view_channel = overwrite.read_message_history = True
                entry[target] = overwrite
            await panel.edit(overwrites=entry, reason="Keep the WSRP verification entrance accessible")
        channels = await guild.fetch_channels()
        categories = [c for c in channels if isinstance(c, discord.CategoryChannel)]
        by_id = {c.id: c for c in categories}
        independent = [c for c in channels if not isinstance(c, discord.CategoryChannel)
                       and (c.id == TRANSCRIPTS or (getattr(c, "topic", None) or "").startswith("wsrp-ticket/")
                            or c.category_id not in by_id or c.overwrites != by_id[c.category_id].overwrites)]
        failed, updated = [], 0
        for ch in independent + categories:
            if ch.id in (excluded.id, panel.id, records.channel.id):
                continue
            if not ch.permissions_for(guild.default_role).view_channel:
                restricted = ch.overwrites_for(pending)
                if restricted.view_channel is True:
                    restricted.view_channel = False
                    try:
                        await ch.set_permissions(pending, overwrite=restricted, reason="Require verification for channel access")
                        updated += 1
                    except discord.HTTPException:
                        failed.append(str(ch.id))
                continue
            changes = ch.overwrites
            # Otherwise another role’s explicit allow could bypass the verification gate.
            for target, existing in changes.items():
                if target not in (verified, guild.me) and existing.view_channel is True:
                    existing.view_channel = None
            for target in (guild.default_role, pending, verified, guild.me):
                overwrite = ch.overwrites_for(target)
                overwrite.view_channel = target in (verified, guild.me)
                changes[target] = overwrite
            if ch.id == TRANSCRIPTS or (getattr(ch, "topic", None) or "").startswith("wsrp-ticket/"):
                changes[verified].view_channel = False
            try:
                await ch.edit(overwrites=changes, reason="Restrict public WSRP channels to verified members")
                updated += 1
            except discord.HTTPException:
                failed.append(str(ch.id))
        # A synced channel inherits category changes, so restore its original overwrites last.
        if excluded.category_id in by_id and excluded.overwrites != excluded_overwrites:
            try:
                await excluded.edit(overwrites=excluded_overwrites,
                                    reason="Exclude the command channel from the verification lock")
            except discord.HTTPException:
                failed.append(str(excluded.id))
        result = f"Verification lock updated {updated} public channels or categories, excluding {excluded.mention}. Synced channels inherit their category. Members can verify in {panel.mention}."
        if failed:
            result += "\nCould not update: " + ", ".join(failed)
        await message.channel.send(result[:2000])


async def refresh_verification_banner(guild):
    if not discord.utils.get(guild.text_channels, topic=LEDGER_TOPIC):
        return
    async with records_lock:
        await records.load(guild)
        channel = guild.get_channel(records.panel) if records.panel else None
    if channel:
        async for post in channel.history(limit=None):
            if post.author.id == guild.me.id and post.components:
                if any("wsrp:verify:v1" in json.dumps(c.to_dict()) for c in post.components):
                    await deliver_panel(post, view=VerificationPanel(), allowed_mentions=discord.AllowedMentions.none())


async def verification_command(message):
    command = message.content.strip().lower()
    if command == "$verify lock":
        if not message.author.guild_permissions.administrator:
            return
        try:
            await lock_channels(message)
        except (discord.HTTPException, VerificationError):
            log.exception("Verification lock failed")
            await message.channel.send("Verification lock could not finish. Check the bot’s channel permissions before retrying.")
    elif command == "$verify":
        if not message.author.guild_permissions.administrator and not message.author.guild_permissions.manage_guild:
            return
        if not isinstance(message.channel, discord.TextChannel) or message.channel.id == TRANSCRIPTS or (message.channel.topic or "").startswith("wsrp-ticket/") or message.channel.topic == LEDGER_TOPIC:
            return await message.channel.send("Post verification in a dedicated member-facing text channel.")
        await deliver_panel(message.channel, view=VerificationPanel())
        await records.set_panel(message.guild, message.channel.id)
    try:
        await message.delete()
    except (discord.Forbidden, discord.NotFound):
        pass
