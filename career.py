"""Private staff applications and role-restricted review."""
import asyncio
import logging
import re

import discord

MAIN_GUILD = 1579407108598669435
REVIEW_CHANNEL = 1583311183241289870
REVIEW_ROLE = 1583311262492663931
STAFF_INVITE = "https://discord.gg/Pz7kWG3JsN"
BANNER = "https://raw.githubusercontent.com/landondpaynepc-debug/WSRP-Automations/main/assets/crp-opportunities.png"
NO_PINGS = discord.AllowedMentions.none()
log = logging.getLogger(__name__)
active_applicants = set()
review_locks = {}

QUESTIONS = (
    "What is your Discord username and User ID?",
    "What is your Roblox username?",
    "How old are you?",
    "What is your time zone, and how many hours can you dedicate weekly?",
    "Why are you interested in joining the Carolina Roleplay Staff Team? (3+ sentences)",
    "What previous staffing experience do you have, and what did you learn from it? (2+ sentences)",
    "What makes you stand out from other applicants, and what can you contribute to our community? (3+ sentences)",
    "What does professionalism mean to you, and why is it important as a staff member? (2+ sentences)",
    "Define the following roleplay terms and provide an example of each: RDM, VDM, FRP, NLR, LTAP, and Metagaming.",
    "A player reports another individual for RDM, but neither party has sufficient evidence. How would you handle the situation? (3+ sentences)",
    "You witness a close friend violating multiple server rules. How would you handle the situation while remaining unbiased? (3+ sentences)",
    "You witness another staff member abusing their administrative permissions. What actions would you take? (3+ sentences)",
    "Do you agree to follow the Staff Handbook, respect the Chain of Command, maintain confidentiality, and uphold Carolina Roleplay's professional standards, understanding that failure to do so may result in disciplinary action or termination?",
)


def question_embed(index):
    section = ("General Information" if index < 4 else "Experience & Qualifications" if index < 8
               else "Knowledge & Scenarios" if index < 12 else "Acknowledgment")
    return discord.Embed(title=f"{section} | Question {index + 1}/{len(QUESTIONS)}", description=QUESTIONS[index])


def dm_embed(title, description):
    return discord.Embed(title=title, description=description)


def text_units(text):
    return len(text.encode("utf-16-le")) // 2


def answer_chunks(text, limit=900):
    chunks, current, size = [], [], 0
    for char in text:
        count = text_units(char)
        if size + count > limit:
            chunks.append("".join(current))
            current, size = [], 0
        current.append(char)
        size += count
    if current:
        chunks.append("".join(current))
    return chunks or ["(No answer)"]


def application_embeds(user, answers):
    """Keep every answer visible while respecting Discord's embed limits."""
    pages = []

    def new_page():
        embed = discord.Embed(title="Staff Application | Answers", description=f"Applicant: {user.mention}")
        embed.set_footer(text=f"Applicant ID: {user.id}")
        return embed

    page = new_page()
    size = text_units(page.title) + text_units(page.description) + text_units(page.footer.text)
    for index, answer in enumerate(answers):
        chunks = answer_chunks(answer)
        for part, chunk in enumerate(chunks):
            label = f"{index + 1}. {QUESTIONS[index]}" if part == 0 else f"{index + 1}. Answer continued"
            label = label[:256]
            field_size = text_units(label) + text_units(chunk)
            if len(page.fields) >= 25 or size + field_size > 5300:
                pages.append(page)
                page = new_page()
                size = text_units(page.title) + text_units(page.description) + text_units(page.footer.text)
            page.add_field(name=label, value=chunk, inline=False)
            size += field_size
    pages.append(page)
    pages[-1].title = "Staff Application | Pending"
    for index, embed in enumerate(pages):
        embed.description += f"\nAnswers: page {index + 1} of {len(pages)}"
    return pages


async def review_destination(client):
    channel = client.get_channel(REVIEW_CHANNEL)
    if channel is None:
        channel = await client.fetch_channel(REVIEW_CHANNEL)
    guild = getattr(channel, "guild", None)
    if guild is None or guild.get_role(REVIEW_ROLE) is None:
        raise ValueError("Review channel and reviewer role must be in the same server.")
    if channel.permissions_for(guild.default_role).view_channel:
        raise ValueError("Review channel must not be visible to everyone.")
    if not channel.permissions_for(guild.get_role(REVIEW_ROLE)).view_channel:
        raise ValueError("The reviewer role cannot view the review channel.")
    return channel


class ApplyButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="Apply", style=discord.ButtonStyle.secondary, custom_id="carolina:career:apply:v1")

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild_id != MAIN_GUILD:
            await interaction.response.send_message("Please apply from the Carolina Roleplay server.", ephemeral=True)
            return
        user = interaction.user
        if user.id in active_applicants:
            await interaction.response.send_message("You already have an application in progress. Check your DMs.", ephemeral=True)
            return
        active_applicants.add(user.id)
        try:
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                destination = await review_destination(interaction.client)
            except (discord.HTTPException, ValueError, AttributeError):
                log.exception("Staff application review channel is unavailable or improperly configured")
                await interaction.followup.send("Applications are temporarily unavailable. Please contact staff.", ephemeral=True)
                return
            try:
                dm = await user.create_dm()
                await dm.send(embed=dm_embed("Carolina Roleplay | Staff Application", "Thank you for your interest in joining the staff team. Answer each question honestly and professionally using complete sentences. Reply to each question in this DM. Type `cancel` to stop. You have 10 minutes per question."))
            except discord.HTTPException:
                await interaction.followup.send("I couldn't DM you. Enable direct messages from server members and try again.", ephemeral=True)
                return
            await interaction.followup.send("Check your DMs to begin your staff application.", ephemeral=True)
            answers = []
            for index in range(len(QUESTIONS)):
                await dm.send(embed=question_embed(index))
                def check(message):
                    return message.author.id == user.id and message.guild is None and message.channel.id == dm.id
                while True:
                    try:
                        message = await interaction.client.wait_for("message", timeout=600, check=check)
                    except asyncio.TimeoutError:
                        await dm.send(embed=dm_embed("Application timed out", "Press Apply on the panel to start again."))
                        return
                    answer = message.content.strip()
                    if answer.lower() == "cancel":
                        await dm.send(embed=dm_embed("Application canceled", "Your application was canceled."))
                        return
                    if not answer:
                        await dm.send(embed=dm_embed("Written answer needed", "Please reply with a written answer."))
                        continue
                    answers.append(answer)
                    break
            pages = application_embeds(user, answers)
            sent = []
            try:
                for index, embed in enumerate(pages):
                    view = ReviewView() if index == len(pages) - 1 else None
                    sent.append(await destination.send(embed=embed, view=view, allowed_mentions=NO_PINGS))
            except discord.HTTPException:
                log.exception("Could not submit staff application to review channel")
                for post in sent:
                    try:
                        await post.delete()
                    except discord.HTTPException:
                        log.exception("Could not remove an incomplete application page")
                await dm.send(embed=dm_embed("Application not submitted", "I couldn't submit your application. Please contact staff before trying again."))
                return
            await dm.send(embed=dm_embed("Application submitted", "Thank you for your interest in Carolina Roleplay! Your application has been submitted for review. Please remain patient while staff reviews it.\n\n**Carolina Roleplay**\n*Staff Management Team*"))
        except discord.HTTPException:
            log.exception("Staff application DM failed")
        finally:
            active_applicants.discard(user.id)


class CareerPanel(discord.ui.LayoutView):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Container(
            discord.ui.MediaGallery(discord.MediaGalleryItem(BANNER, description="Carolina Roleplay Opportunities")),
            discord.ui.Separator(),
            discord.ui.TextDisplay("## Career Opportunities\nJoin the Carolina Roleplay staff team! Press Apply to answer the application questions privately in DMs. Our staff management team will review your answers."),
            discord.ui.Section(discord.ui.TextDisplay("**Staff Application**\nApply to join the Carolina Roleplay Staff Team."), accessory=ApplyButton()),
            discord.ui.TextDisplay("-# Carolina Roleplay | Staff Management Team"),
        ))


async def decide(interaction, accepted):
    if interaction.guild is None or interaction.channel_id != REVIEW_CHANNEL or not any(role.id == REVIEW_ROLE for role in getattr(interaction.user, "roles", [])):
        await interaction.response.send_message("Only the designated review team can review applications here.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    lock = review_locks.setdefault(interaction.message.id, asyncio.Lock())
    async with lock:
        try:
            message = await interaction.channel.fetch_message(interaction.message.id)
            if not message.embeds or message.embeds[0].title != "Staff Application | Pending":
                await interaction.followup.send("This application has already been reviewed.", ephemeral=True)
                return
            match = re.fullmatch(r"Applicant ID: (\d+)", message.embeds[0].footer.text or "")
            if not match:
                await interaction.followup.send("I couldn't identify the applicant. Please contact an administrator.", ephemeral=True)
                return
            applicant = await interaction.client.fetch_user(int(match.group(1)))
            if accepted:
                notice = f"Congratulations! Your Carolina Roleplay staff application has been accepted. Please join the staff server to complete onboarding: {STAFF_INVITE}"
            else:
                notice = "Thank you for applying to the Carolina Roleplay Staff Team. Your application was not accepted at this time."
            await applicant.send(embed=dm_embed("Application accepted" if accepted else "Application update", notice))
            embed = message.embeds[0].copy()
            embed.title = "Staff Application | Accepted" if accepted else "Staff Application | Declined"
            embed.description = (embed.description or "") + f"\nReviewed by: {interaction.user.mention}"
            await message.edit(embed=embed, view=None, allowed_mentions=NO_PINGS)
        except discord.HTTPException:
            log.exception("Could not finish staff application review")
            await interaction.followup.send("I couldn't complete the review. The applicant may have DMs disabled; please check and try again.", ephemeral=True)
            return
        await interaction.followup.send("Application reviewed and the applicant was notified.", ephemeral=True)


class ReviewView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success, custom_id="carolina:career:accept:v1")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        await decide(interaction, True)

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.secondary, custom_id="carolina:career:decline:v1")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        await decide(interaction, False)

