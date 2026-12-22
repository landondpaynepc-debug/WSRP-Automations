"""Private staff onboarding for Carolina Operations."""

import discord

STAFF_GUILD = 1583263987909263362
ONBOARDING_ROLES = (1583267152029294776, 1583264043806761010, 1584682941336785056)
MAIN_GUILD = 1579407108598669435
MAIN_ONBOARDING_ROLES = (1579408438579044412, 1579410609345138779, 1579410561156911174, 1579407246235017310, 1579407246813560862)

SECTIONS = (
    ("Section I | Introduction", (
        "Welcome to the Carolina Roleplay staff team! You are trusted to help the community, "
        "keep roleplay fair, and set a positive example. Staff work is about helping players "
        "and supporting the team, not just having commands or powers.\n\n"
        "Your actions in game and on Discord reflect on the whole team. Be fair, consistent, "
        "and professional, and ask management whenever you need help."
    )),
    ("Section II | Staff conduct", (
        "**Professionalism**\nStay calm and respectful, even in difficult situations. "
        "Treat everyone fairly and avoid arguments, harassment, and favoritism.\n\n"
        "**Commands**\nUse staff commands only for authorized duties. Do not abuse them, "
        "interrupt roleplay without a valid reason, or use them for an unfair advantage.\n\n"
        "**Communication and accountability**\nWrite clearly and professionally. Follow "
        "staff instructions, accept responsibility for your actions, and report concerns to management."
    )),
    ("Section III | Activity & shifts", (
        "Be active and attentive when you are on duty. Follow the server's current shift, "
        "break, activity, and quota requirements, and notify management if you need help "
        "meeting them.\n\n"
        "Promotions depend on performance, professionalism, initiative, and management review. "
        "Ask management for the current requirements."
    )),
    ("Section IV | Moderation", (
        "Remain neutral and gather evidence before making a decision. Ask brief, relevant "
        "questions and consider clips, screenshots, and witness accounts.\n\n"
        "Follow Carolina Roleplay's current rules and punishment guide. Explain the reason "
        "for an action, document it when required, and let the player know how to appeal. "
        "Ask a supervisor when you are unsure.\n\n"
        "Follow the server's current restrictions on vehicles, roleplays, weapons, uniforms, and liveries."
    )),
    ("Section V | Scene management", (
        "Keep scenes fair and realistic. Gather the facts, ask concise questions, and explain "
        "any action you take. Avoid moderating your own scenes; contact another staff member "
        "or a supervisor when there is a conflict of interest.\n\n"
        "Use peace timers only when appropriate and follow the current server procedure.\n\n"
        "**Common terms**\n"
        "**RDM:** harming or killing without a valid roleplay reason.\n"
        "**VDM:** using a vehicle to harm or kill without a valid reason.\n"
        "**FRP:** unrealistic actions that break roleplay.\n"
        "**Fear RP:** showing realistic fear when your life is in danger.\n"
        "**NITRP:** joining without an intention to roleplay properly.\n"
        "**GTA driving:** reckless or unrealistic driving."
    )),
)


def handbook_embeds():
    return [discord.Embed(title=title, description=description) for title, description in SECTIONS]


class AgreementView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Yes, I agree", style=discord.ButtonStyle.success, custom_id="carolina:onboarding:agree:v1")
    async def agree(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is not None:
            await interaction.response.send_message("Please use the agreement in your direct messages.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        assignments = []
        for guild_id, role_ids, label in (
            (STAFF_GUILD, ONBOARDING_ROLES, "staff server"),
            (MAIN_GUILD, MAIN_ONBOARDING_ROLES, "main server"),
        ):
            guild = interaction.client.get_guild(guild_id)
            if guild is None:
                await interaction.followup.send(f"I can't reach the {label}. Please contact management.")
                return
            try:
                member = await guild.fetch_member(interaction.user.id)
            except discord.NotFound:
                await interaction.followup.send(f"You must join the {label} before completing onboarding.")
                return
            except discord.HTTPException:
                await interaction.followup.send(f"I couldn't check your membership in the {label}. Please try again or contact management.")
                return
            roles = [guild.get_role(role_id) for role_id in role_ids]
            me = guild.me
            if any(role is None for role in roles) or me is None or not me.guild_permissions.manage_roles or any(role >= me.top_role for role in roles if role):
                await interaction.followup.send(f"I couldn't assign roles in the {label}. Please ask management to check my role permissions and role order.")
                return
            assignments.append((member, [role for role in roles if role not in member.roles]))
        if not any(missing for _, missing in assignments):
            await interaction.followup.send("You're already onboarded and have the roles in both servers.")
            return
        try:
            for member, missing in assignments:
                if missing:
                    await member.add_roles(*missing, reason="Staff member agreed to the Carolina Roleplay onboarding handbook")
        except discord.HTTPException:
            await interaction.followup.send("I couldn't add every role in both servers. Some may already have been added. Please try Yes again or contact management.")
            return
        await interaction.followup.send("Thank you for agreeing! Your onboarding roles have been added in both servers. Welcome to the team.")

    @discord.ui.button(label="No, I do not agree", style=discord.ButtonStyle.secondary, custom_id="carolina:onboarding:decline:v1")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is not None:
            await interaction.response.send_message("Please use the agreement in your direct messages.", ephemeral=True)
            return
        await interaction.response.send_message("You have not agreed, so no onboarding roles were added. Please contact management if you have questions.")


class OnboardingPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Onboarding", style=discord.ButtonStyle.secondary, custom_id="carolina:onboarding:start:v1")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild_id != STAFF_GUILD:
            await interaction.response.send_message("This panel is only available in the staff server.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await interaction.user.send(
                content="Welcome to Carolina Roleplay staff onboarding! Please read each section below, then choose whether you agree.",
                embeds=handbook_embeds(), view=AgreementView(), allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.Forbidden:
            await interaction.followup.send("I couldn't DM you. Please enable direct messages from server members and press Onboarding again.", ephemeral=True)
            return
        except discord.HTTPException:
            await interaction.followup.send("I couldn't send your onboarding DM. Please try again or contact management.", ephemeral=True)
            return
        await interaction.followup.send("I've sent your onboarding information in a DM.", ephemeral=True)


def panel_embed():
    return discord.Embed(
        title="Carolina Roleplay | Staff Onboarding",
        description="Welcome to the staff team! Press **Onboarding** to receive the staff handbook in a private message. Read each section and respond to the agreement to complete onboarding.",
    )

