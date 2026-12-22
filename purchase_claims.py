"""Verify Dock-linked Roblox purchases before assigning boutique roles."""
import asyncio
import logging
import os

import aiohttp
import discord

GUILD_ID = 1579407108598669435
PASSES = (("VIP", 2132580728, 1582215721008627825),
          ("Premium", 2132322315, 1579424874781474866))
log = logging.getLogger(__name__)
in_progress = set()


class ClaimError(Exception):
    pass


async def linked_roblox_id(session, discord_id, guild_id):
    key = os.getenv("DOCK_API_KEY")
    if not key:
        raise ClaimError("Purchase claims are unavailable. Please ask staff to check the Dock API key.")
    async with session.get("https://api.docksys.xyz/v2/discord",
                           params={"discordId": str(discord_id), "guildId": str(guild_id)},
                           headers={"Authorization": f"Bearer {key}"}, allow_redirects=False) as response:
        if response.status == 404:
            raise ClaimError("Link your Roblox account through Dock first, then try again.")
        if response.status != 200:
            raise ClaimError("Dock couldn't confirm your account right now. Please try again later.")
        payload = await response.json(content_type=None)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or str(data.get("discordId")) != str(discord_id):
        raise ClaimError("Dock returned an invalid account link. Please contact staff.")
    roblox_id = str(data.get("robloxId", ""))
    if not roblox_id.isdecimal() or int(roblox_id) <= 0:
        raise ClaimError("Dock did not return a valid linked Roblox account. Please contact staff.")
    return roblox_id


async def owns_pass(session, roblox_id, pass_id):
    url = f"https://inventory.roblox.com/v1/users/{roblox_id}/items/GamePass/{pass_id}"
    async with session.get(url, allow_redirects=False) as response:
        if response.status != 200:
            raise ClaimError("Roblox couldn't confirm your purchases. Check your inventory privacy settings and try again later.")
        payload = await response.json(content_type=None)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ClaimError("Roblox returned an unexpected purchase response. Please try again later.")
    return any(isinstance(item, dict) and str(item.get("id")) == str(pass_id)
               and item.get("type") == "GamePass" for item in data)


class ClaimPurchase(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Claim Purchase", style=discord.ButtonStyle.secondary,
                         custom_id="crp:boutique:claim:v1")

    async def callback(self, interaction):
        if interaction.guild_id != GUILD_ID:
            return await interaction.response.send_message("Claim purchases in the Carolina Roleplay server.", ephemeral=True)
        user_id = interaction.user.id
        if user_id in in_progress:
            return await interaction.response.send_message("Your purchase check is already running.", ephemeral=True)
        in_progress.add(user_id)
        try:
            await interaction.response.defer(ephemeral=True, thinking=True)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                roblox_id = await linked_roblox_id(session, user_id, interaction.guild_id)
                results = await asyncio.gather(*(owns_pass(session, roblox_id, pass_id)
                                                 for _, pass_id, _ in PASSES))
            owned = [(name, role_id) for (name, _, role_id), result in zip(PASSES, results) if result]
            if not owned:
                raise ClaimError("No VIP or Premium purchase was found on your Dock-linked Roblox account.")
            guild = interaction.guild
            member = interaction.user
            roles = []
            for name, role_id in owned:
                role = guild.get_role(role_id)
                if role is None or not role.is_assignable():
                    raise ClaimError(f"The {name} role cannot be assigned. Please contact staff.")
                if role not in member.roles:
                    roles.append(role)
            if roles:
                await member.add_roles(*roles, reason="Verified Roblox game pass purchase")
            names = ", ".join(name for name, _ in owned)
            await interaction.followup.send(f"Purchase verified! Your **{names}** role is ready.", ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())
        except ClaimError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, TypeError):
            log.exception("Purchase claim lookup failed for Discord user %s", user_id)
            await interaction.followup.send("The purchase check is temporarily unavailable. Please try again later.", ephemeral=True)
        except discord.HTTPException:
            log.exception("Could not assign purchase roles for Discord user %s", user_id)
            await interaction.followup.send("I couldn't assign your role. Please ask staff to check my permissions.", ephemeral=True)
        finally:
            in_progress.discard(user_id)

