# Wisconsin State Roleplay Automations

Post `.assistance` in the channel where members should see the panel. Staff, Management, Ownership and administrators can publish it. The panel includes the bundled WSRP banner. Members choose a team and describe their request privately. Repeat requests direct the member to their existing ticket for that team.

## Setup

1. Install Python 3.11 or later and run `python -m pip install -r requirements.txt`.
2. In the Discord Developer Portal, enable **Server Members Intent** and **Message Content Intent**. Invite the bot to Wisconsin State Roleplay.
3. Grant View Channels, Send Messages, Embed Links, Attach Files, Read Message History, Manage Messages, Manage Channels and Manage Roles. Position the bot above the member and support roles. Make the support roles mentionable or grant the bot permission to mention them. Restrict the transcript channel to authorized staff since it receives all three teams’ records.
4. Set the host environment variable `DISCORD_TOKEN` and run one instance of `python bot.py`.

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

Grant Manage Nicknames and place the bot above the join role, verified role, and members it needs to rename. Run `.verify` as an administrator or member with Manage Server in a dedicated verification text channel. The newest panel channel becomes the verification entrance. Members enter their Roblox username and prove ownership by adding the temporary code to their public About section. The bot creates a private `wsrp-verification-records` channel for durable links. Keep that channel and its records when redeploying.

Administrators can run `.verify lock` to restrict existing public channels and categories. Synced channels inherit their category, private channels retain their audience, and the verification entrance remains accessible. Run again for new unsynced public channels. Members who already held the verified role before this rollout keep it, and can link Roblox through the panel. Tickets display public Roblox details for linked members; unlinked members can still request support.
