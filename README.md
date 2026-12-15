# Wisconsin State Roleplay Automations

Post `$assistance` in the channel where members should see the panel. Staff, Management, Ownership and administrators can publish it. The panel includes the bundled WSRP banner. Members choose a team and describe their request privately. Repeat requests direct the member to their existing ticket for that team.

## Setup

1. Install Python 3.11 or later and run `python -m pip install -r requirements.txt`.
2. In the Discord Developer Portal, enable **Server Members Intent** and **Message Content Intent**. Invite the bot to Wisconsin State Roleplay.
3. Grant View Channels, Send Messages, Embed Links, Attach Files, Read Message History, Manage Messages, Manage Channels and Manage Roles. Position the bot above the member and support roles. Make the support roles mentionable or grant the bot permission to mention them. Restrict the transcript channel to authorized staff since it receives all three teams’ records.
4. Set `DISCORD_TOKEN` and `DOCK_API_KEY` in the host environment, then run one instance of `python bot.py`. Create a Dock API key with permission to read Discord verification status for this server.

## Discord routing

| Purpose | Discord ID |
| --- | --- |
| Wisconsin State Roleplay | 1579407108598669435 |
| Ticket destination | 1579419232490360996 |
| General Support / Staff | 1579408438579044412 |
| Management Support | 1579407244787982388 |
| Ownership Support | 1579407241818415246 |
| Welcome channel | 1579409676154576971 |
| Verified role | 1579408439187349544 |
| Unverified role on join | 1579424549923987496 |
| Transcript channel | 1579420315329765376 |

When the ticket destination is a category, private ticket channels appear beneath it. For a text destination, the bot posts a link there and creates the private channel in the same category. The requester, assigned team, bot and Discord administrators can view the conversation.

The assigned team or an administrator can select **Close ticket** and confirm. The bot uploads a chronological JSON Lines transcript with timestamps, authors, messages, embeds and attachment references before deleting the ticket channel. Attachment links are recorded, and file contents are not archived.

New members receive the unverified role. After they prove ownership of a Roblox account, the bot sets their nickname to the Roblox username, adds the verified role, and removes the unverified role. Discord exempts the server owner from nickname changes.

## Verification

Set the Render environment variable `DOCK_API_KEY` to a Dock API key that can read Discord verification status for this server. Keep the key private; do not commit it or share it in chat.

Members select **Verify with Dock** on the panel, open their private Dock verification link, then return to Discord and select **I’ve verified — check status**. After Dock confirms the linked Discord and Roblox accounts, the bot saves the Roblox link, applies the verified role, removes the unverified role, and updates the member’s nickname.

Administrators can run `$verify lock` to restrict public channels and categories to verified members. The channel where the command is run is excluded from the lock. Run the command again for channels created later.
