"""Staff-created low-player-count announcement."""
import time
from urllib.parse import quote

import discord

BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-session-boost.png"
STAFF_ROLE_ID = 1579408438579044412


def roles_for(guild):
    roles = []
    for role in (guild.get_role(STAFF_ROLE_ID), discord.utils.get(guild.roles, name="Session Notifications")):
        if role is not None and all(existing.id != role.id for existing in roles):
            roles.append(role)
    return roles


def panel(join_code, author_id, roles):
    view = discord.ui.LayoutView(timeout=None)
    card = discord.ui.Container(
        discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Session Boost")),
        discord.ui.Separator(),
    )
    if roles:
        card.add_item(discord.ui.TextDisplay(" ".join(role.mention for role in roles)))
    card.add_item(discord.ui.TextDisplay(
        "## Low Player Count\n"
        "Our in-game server has dropped in players, and plenty of spots have opened up. Feel free to join!\n"
        f"-# Posted by <@{author_id}> · <t:{int(time.time())}:f>"
    ))
    if join_code:
        button = discord.ui.Button(label="Quick Join",
            url="https://policeroleplay.community/join/" + quote(str(join_code), safe=""))
    else:
        button = discord.ui.Button(label="Quick Join", style=discord.ButtonStyle.secondary, disabled=True)
        card.add_item(discord.ui.TextDisplay("-# Quick Join is unavailable until the server's join code can be retrieved."))
    card.add_item(discord.ui.ActionRow(button))
    card.add_item(discord.ui.Separator())
    card.add_item(discord.ui.TextDisplay("-# Carolina Roleplay | Session Boost"))
    view.add_item(card)
    return view

