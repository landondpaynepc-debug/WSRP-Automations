"""Staff-server information panel."""
import discord

BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-staff-info.png"
SESSION_LINK = "https://discord.com/channels/1579407108598669435/1579409279394521178"
MELONEY_LINK = "https://melon.ly/join/NRRYBJ"


def panel():
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(
        discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Staff Info")),
        discord.ui.Separator(),
        discord.ui.TextDisplay(
            "## Staff Information\n"
            f"**Meloney:** [Join here]({MELONEY_LINK}) · Code: `NRRYBJ`\n\n"
            "### Staff Quota\n"
            "**Required hours:** 5 hours per week\n"
            "**Quota reset:** Every Sunday\n\n"
            "**Session times:** 4 PM CST, 6 PM CST, and 8 PM CST\n\n"
            "### Session Commands\n"
            "**Session Shut Down:** `$ssd`\n"
            "**Session Vote:** `$ssv`\n"
            "**Session Start:** `$ssu`\n\n"
            f"Please only use session commands in [sessions]({SESSION_LINK}) in the main server."
        ),
        discord.ui.Separator(),
        discord.ui.TextDisplay(
            "### Moderation Commands\n"
            "**`$timeout @member 10m <reason>`**\n"
            "Temporarily restrict a member’s messages and voice activity.\n\n"
            "**`$untimeout @member <reason>`**\n"
            "Lift an active timeout.\n\n"
            "**`$kick @member <reason>`**\n"
            "Remove a member from the server.\n\n"
            "**`$ban @member <reason>`**\n"
            "Ban a current member and preserve message history.\n\n"
            "**`$unban user_id <reason>`**\n"
            "Allow a banned user to rejoin.\n\n"
            "**`$purge count`**\n"
            "Clear up to 100 recent messages. Pinned messages and interactive panels are preserved.\n\n"
            "-# Use moderation commands in the main server. `$ban` and `$unban` require an authorized role and Discord’s Ban Members permission."
        ),
        discord.ui.Separator(),
        discord.ui.TextDisplay("-# Carolina Roleplay | Staff Information"),
    ))
    return view
