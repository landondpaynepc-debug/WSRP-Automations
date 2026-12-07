# Wisconsin State Roleplay Assistance

Install Python 3.11 or newer and run `python -m pip install -r requirements.txt`. Set the DISCORD_TOKEN environment variable, enable Message Content Intent in the Discord Developer Portal, and run `python bot.py`.

Give the bot View Channels, Manage Channels, Manage Roles (for permission overwrites), Send Messages, Read Message History, Attach Files and Manage Messages. Place its role above the support roles. To notify a support role, make it mentionable or give the bot Mention Everyone in ticket channels.

Staff post the panel with `.assistance` in the desired channel. Attach the Wisconsin State Roleplay assistance PNG to that command. Members choose a team and enter their request privately. Each member can have one open ticket per team. The assigned team can resolve the ticket using the confirmation button, which deletes the ticket channel.

If the configured destination is a category, tickets appear directly beneath it. If it is a text channel, private tickets appear in its category and the destination receives a link without the request details.
