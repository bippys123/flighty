import os
import re
import json
import random
import string
import asyncio
import datetime
import urllib.parse
from zoneinfo import ZoneInfo
from collections import Counter
import aiohttp
from aiohttp import web
import discord
from discord.ext import commands, tasks
from discord import ui, app_commands

TOKEN = os.environ.get("TOKEN", "").strip()
CLIENT_ID = os.environ.get("CLIENT_ID", "").strip()
CLIENT_SECRET = os.environ.get("CLIENT_SECRET", "").strip()
RENDER_URL = os.environ.get("RENDER_URL", "").strip().rstrip("/")

STAFF_ROLE_ID = int(os.environ.get("STAFF_ROLE_ID", "0").strip())
APPROVED_ROLE_ID = int(os.environ.get("APPROVED_ROLE_ID", "0").strip())
APPLICATIONS_CATEGORY_ID = int(os.environ.get("APPLICATIONS_CATEGORY_ID", "0").strip())
SERVER_LOGS_CHANNEL_ID = int(os.environ.get("SERVER_LOGS_CHANNEL_ID", "0").strip())
MAIN_CHANNEL_ID = int(os.environ.get("MAIN_CHANNEL_ID", "0").strip())

FLIGHT_CHANNEL_ID = int(os.environ.get("FLIGHT_CHANNEL_ID", "0").strip())
FLIGHT_ROLE_ID = int(os.environ.get("FLIGHT_ROLE_ID", "0").strip())
TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "America/Los_Angeles").strip())

REDIRECT_URI = f"{RENDER_URL}/callback"
TOKENS_FILE = "user_tokens.json"

RANKS = [
    ("Nitō Kūshi (A2C)", "A2C"),
    ("Ittō Kūshi (A1C)", "A1C"),
    ("Kūshichō (AL)", "AL"),
    ("Santō Kūsō (SSgt)", "SSgt"),
    ("Nitō Kūsō (TSgt)", "TSgt"),
    ("Ittō Kūsō (MSgt)", "MSgt"),
    ("Kūsōchō (SMSgt)", "SMSgt"),
    ("Jun Kūi (WO)", "WO"),
    ("Santō Kūi (2LT)", "2LT"),
    ("Nitō Kūi (1LT)", "1LT"),
    ("Ittō Kūi (CPT)", "CPT"),
    ("Santō Kūsa (MAJ)", "MAJ"),
    ("Nitō Kūsa (LTC)", "LTC"),
    ("Ittō Kūsa (COL)", "COL"),
    ("Kūshō-ho (MG)", "MG"),
    ("Kūshō (LTG)", "LTG"),
    ("taru-Kūshō (GEN)", "GEN"),
    ("3iC", "3iC"),
    ("2iC", "2iC"),
    ("CiC", "CiC"),
]
SQUADRONS_FILE = "squadrons.json"
SQUADRON_NAMES = ["Hanoi", "Ryu", "Arashi", "Karasu"]
SQUADRON_CHANNELS = {
    "Hanoi": int(os.environ.get("HANOI_CHANNEL_ID", "0").strip()),
    "Ryu": int(os.environ.get("RYU_CHANNEL_ID", "0").strip()),
    "Arashi": int(os.environ.get("ARASHI_CHANNEL_ID", "0").strip()),
    "Karasu": int(os.environ.get("KARASU_CHANNEL_ID", "0").strip()),
}
SPAM_CHANNEL_ID = int(os.environ.get("SPAM_CHANNEL_ID", "0").strip())
ADMIN_CHAT_CHANNEL_ID = int(os.environ.get("ADMIN_CHAT_CHANNEL_ID", "0").strip())
SPAM_WARNINGS = {}
RECENT_MESSAGES = {}

def load_squadrons() -> dict:
    if os.path.exists(SQUADRONS_FILE):
        with open(SQUADRONS_FILE, "r") as f:
            return json.load(f)
    return {s: [] for s in SQUADRON_NAMES}

def save_squadrons(data: dict):
    with open(SQUADRONS_FILE, "w") as f:
        json.dump(data, f, indent=2)

def find_squadron_role(guild: discord.Guild, squad_name: str) -> discord.Role | None:
    target = squad_name.strip().lower()
    for role in guild.roles:
        if role.name.strip().lower() == target:
            return role
    return None


def load_tokens() -> dict:
    if os.path.exists(TOKENS_FILE):
        with open(TOKENS_FILE, "r") as f:
            return json.load(f)
    return {}

def save_user_token(user_id: str, data: dict):
    tokens = load_tokens()
    tokens[user_id] = data
    with open(TOKENS_FILE, "w") as f:
        json.dump(tokens, f, indent=2)

async def fetch_user_guilds(access_token: str) -> tuple[list[str], str]:
    if not access_token:
        return [], "No access token saved"
    headers = {"Authorization": f"Bearer {access_token}"}
    api_guilds = "https://discord.com" + "/api/v10" + "/users/@me/guilds"
    async with aiohttp.ClientSession() as session:
        async with session.get(api_guilds, headers=headers) as resp:
            if resp.status == 200:
                guilds = await resp.json()
                return [g["name"] for g in guilds], "OK"
            err_text = await resp.text()
            return [], f"HTTP {resp.status}: {err_text[:150]}"

def generate_flight_code() -> str:
    return "".join(random.choices(string.ascii_uppercase, k=3))

def build_flight_message() -> str:
    code = generate_flight_code()
    role_mention = f"<@&{FLIGHT_ROLE_ID}>" if FLIGHT_ROLE_ID else "@everyone"
    return (
        f"{role_mention}  This week's flight code: [{code}]\n\n"
        f"Format:\n"
        f"(Squadron)-(Number)[Flight Code][JDAF]"
    )

def find_guild_rank_role(guild: discord.Guild, role_name: str, header: str) -> discord.Role | None:
    exact = discord.utils.get(guild.roles, name=role_name)
    if exact:
        return exact
    for role in guild.roles:
        if role.name == header or role.name.endswith(f"({header})"):
            return role
    return None

def get_rank_index(member: discord.Member) -> int:
    highest = -1
    for i, (role_name, header) in enumerate(RANKS):
        for role in member.roles:
            if role.name == role_name or role.name == header or role.name.endswith(f"({header})"):
                highest = i
    return highest

def get_rank_group(rank_idx: int) -> tuple[int, str]:
    """Maps a rank index (0–19) to its command group tier and label."""
    if rank_idx < 0:
        return (-1, "Unranked")
    if rank_idx <= 6:
        return (0, "Enlisted / NCO (A2C–SMSgt)")
    if rank_idx == 7:
        return (1, "Warrant Officer (WO)")
    if rank_idx <= 10:
        return (2, "Junior Command (2LT–CPT)")
    if rank_idx <= 13:
        return (3, "Senior Command (MAJ–COL)")
    if rank_idx <= 16:
        return (4, "High Command (MG–GEN)")
    return (5, "Command Staff (3iC–CiC)")

def format_nickname(member: discord.Member, new_header: str) -> str:
    current_name = member.display_name
    clean_name = re.sub(r"^\[[^\]]+\]\s*", "", current_name).strip()
    if not clean_name:
        clean_name = member.name
    return f"[{new_header}] {clean_name}"[:32]

async def handle_home(request):
    return web.Response(text="Flighty status: All systems operational. If you have issues with the service, please ping an admin.")

async def handle_callback(request):
    code = request.query.get("code")
    if not code:
        return web.Response(text="Missing authorization code.", status=400)

    data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    api_token = "https://discord.com" + "/api/v10" + "/oauth2/token"
    api_me = "https://discord.com" + "/api/v10" + "/users/@me"

    async with aiohttp.ClientSession() as session:
        async with session.post(api_token, data=data, headers=headers) as resp:
            token_json = await resp.json()
            if resp.status != 200:
                return web.Response(text=f"OAuth2 Error: {token_json}", status=400)

        access_token = token_json["access_token"]
        refresh_token = token_json.get("refresh_token")

        auth_headers = {"Authorization": f"Bearer {access_token}"}
        async with session.get(api_me, headers=auth_headers) as user_resp:
            user_json = await user_resp.json()
            user_id = str(user_json["id"])
            username = user_json["username"]

    guilds, _ = await fetch_user_guilds(access_token)
    save_user_token(user_id, {
        "username": username,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "guilds": guilds
    })

    return web.Response(
        text="Verification complete! Close this tab, return to Discord, and click 2. Fill Out Application.",
        content_type="text/plain"
    )

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_home)
    app.router.add_get("/callback", handle_callback)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"Web server listening on port {port}")

class UnifiedBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(EnlistView())
        self.add_view(StepTwoView())
        self.add_view(ReviewView())
        await start_web_server()


    async def on_ready(self):
        print(f"Logged in as {self.user} (ID: {self.user.id})")
        if not daily_server_check.is_running():
            daily_server_check.start()
        if not daily_midnight_check.is_running():
            daily_midnight_check.start()

bot = UnifiedBot()
class EnlistView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Enlist / Apply", style=discord.ButtonStyle.green, custom_id="enlist_button")
    async def enlist_button(self, interaction: discord.Interaction, button: ui.Button):
        try:
            tokens = load_tokens()
            user_id = str(interaction.user.id)

            if user_id not in tokens:
                params = urllib.parse.urlencode({
                    "client_id": CLIENT_ID,
                    "response_type": "code",
                    "redirect_uri": REDIRECT_URI,
                    "scope": "identify guilds",
                })
                oauth_url = "https://discord.com" + "/oauth2/authorize?" + params
                view = StepTwoView(oauth_url)
                await interaction.response.send_message(
                    "**Step 1:** Click **1. Verify Servers** below and authorize in your browser.\n"
                    "**Step 2:** Come back here and click **2. Fill Out Application**!",
                    view=view,
                    ephemeral=True
                )
                return

            await interaction.response.send_modal(ApplicationModal())
        except Exception as e:
            print(f"Enlist button error: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message(f"Error: {e}", ephemeral=True)

class StepTwoView(ui.View):
    def __init__(self, oauth_url: str = "https://discord.com"):
        super().__init__(timeout=None)
        self.add_item(ui.Button(label="1. Verify Servers", url=oauth_url, row=0))

    @ui.button(label="2. Fill Out Application", style=discord.ButtonStyle.green, custom_id="step_two_apply", row=1)
    async def open_app_button(self, interaction: discord.Interaction, button: ui.Button):
        try:
            tokens = load_tokens()
            if str(interaction.user.id) not in tokens:
                await interaction.response.send_message(
                    "Please click **1. Verify Servers** first, then click this button again.",
                    ephemeral=True
                )
                return
            await interaction.response.send_modal(ApplicationModal())
        except Exception as e:
            print(f"Step 2 error: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message(f"Error opening form: `{e}`", ephemeral=True)

class ApplicationModal(ui.Modal, title="Server Enlistment Application"):
    ign = ui.TextInput(label="1. In-Game Name / Username", placeholder="Enter your username...", required=True)
    age = ui.TextInput(label="2. Age", placeholder="e.g., 21", max_length=3, required=True)
    timezone = ui.TextInput(label="3. Timezone / Region", placeholder="e.g., PST, EST, GMT+1", max_length=30, required=True)
    referral = ui.TextInput(label="4. How did you find this server?", placeholder="e.g., Friend, Disboard...", max_length=100, required=True)
    reason = ui.TextInput(
        label="5. Why do you want to join?",
        style=discord.TextStyle.paragraph,
        placeholder="Tell us a bit about yourself and your experience...",
        required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            guild = interaction.guild or bot.get_guild(interaction.guild_id)
            if not guild:
                await interaction.followup.send("Please submit this application inside the server.", ephemeral=True)
                return

            staff_role = guild.get_role(STAFF_ROLE_ID)
            category = guild.get_channel(APPLICATIONS_CATEGORY_ID)
            bot_member = guild.me or guild.get_member(bot.user.id)

            clean_name = "".join(c for c in interaction.user.name.lower() if c.isalnum()) or "user"
            channel_name = f"application-{clean_name}"

            overwrites = {}
            if guild.default_role:
                overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
            if interaction.user:
                overwrites[interaction.user] = discord.PermissionOverwrite(view_channel=False)
            if bot_member:
                overwrites[bot_member] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
            if staff_role:
                overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

            app_channel = await guild.create_text_channel(
                name=channel_name,
                category=category,
                overwrites=overwrites,
                topic=f"Applicant ID: {interaction.user.id}"
            )

            tokens = load_tokens()
            user_data = tokens.get(str(interaction.user.id), {})
            guilds_list, status_msg = await fetch_user_guilds(user_data.get("access_token", ""))
            if not guilds_list:
                guilds_list = user_data.get("guilds", [])
            if guilds_list and isinstance(guilds_list[0], list):
                guilds_list = guilds_list[0]

            servers_text = ", ".join(str(g) for g in guilds_list) if guilds_list else f"None ({status_msg})"
            if len(servers_text) > 1000:
                servers_text = servers_text[:995] + "..."

            embed = discord.Embed(
                title=f"New Application: {interaction.user.display_name}",
                description=f"**Applicant:** {interaction.user.mention} (`{interaction.user.id}`)",
                color=discord.Color.blue()
            )
            embed.add_field(name=self.ign.label, value=self.ign.value, inline=True)
            embed.add_field(name=self.age.label, value=self.age.value, inline=True)
            embed.add_field(name=self.timezone.label, value=self.timezone.value, inline=True)
            embed.add_field(name=self.referral.label, value=self.referral.value, inline=False)
            embed.add_field(name=self.reason.label, value=self.reason.value, inline=False)
            embed.add_field(name=f"All Servers User Is In ({len(guilds_list)})", value=servers_text, inline=False)

            mention_text = staff_role.mention if staff_role else "@here"
            await app_channel.send(content=mention_text, embed=embed, view=ReviewView())
            await interaction.followup.send(
                "Your application has been submitted! Staff will review it shortly.",
                ephemeral=True
            )
        except Exception as e:
            print(f"Modal submit error: {e}")
            await interaction.followup.send(f"Submit Error: `{e}`", ephemeral=True)

class ReviewView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def get_applicant_id(self, channel: discord.TextChannel) -> int | None:
        if channel.topic and "Applicant ID:" in channel.topic:
            return int(channel.topic.split("Applicant ID:")[1].strip())
        return None

    @ui.button(label="Admit", style=discord.ButtonStyle.success, custom_id="admit_app")
    async def admit_button(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        step = "Starting"
        try:
            applicant_id = self.get_applicant_id(interaction.channel)
            member = interaction.guild.get_member(applicant_id)
            approved_role = interaction.guild.get_role(APPROVED_ROLE_ID)

            target_channel = None
            target_guild = bot.get_guild(MAIN_CHANNEL_ID)
            if target_guild:
                target_channel = target_guild.system_channel or (target_guild.text_channels[0] if target_guild.text_channels else None)
            elif MAIN_CHANNEL_ID:
                target_channel = bot.get_channel(MAIN_CHANNEL_ID)
                if not target_channel:
                    try:
                        target_channel = await bot.fetch_channel(MAIN_CHANNEL_ID)
                    except Exception:
                        target_channel = None

            if not target_channel:
                await interaction.followup.send(
                    f"Could not find destination (`MAIN_CHANNEL_ID={MAIN_CHANNEL_ID}`). Make sure the bot is in the second server!",
                    ephemeral=True
                )
                return

            if target_channel.guild.id == interaction.guild.id:
                await interaction.followup.send(
                    f"Setup Error: `MAIN_CHANNEL_ID` (`{MAIN_CHANNEL_ID}`) is inside **{interaction.guild.name}**. Use an ID from your **other** server!",
                    ephemeral=True
                )
                return

            step = f"Creating invite in #{target_channel.name} ({target_channel.guild.name})"
            invite = await target_channel.create_invite(max_age=86400, max_uses=1, unique=True)
            invite_text = f"\nHere is your personal 1-use invite link to **{target_channel.guild.name}** (valid for 24 hours): {invite.url}"

            if member:
                if approved_role and approved_role != interaction.guild.default_role:
                    step = f"Assigning role '{approved_role.name}' in {interaction.guild.name}"
                    await member.add_roles(approved_role)
                try:
                    await member.send(f"Congratulations! Your application has been **approved**!{invite_text}")
                except discord.Forbidden:
                    pass

            step = "Closing ticket channel"
            await interaction.followup.send(f"Application **admitted** by {interaction.user.mention}. Closing channel in 5 seconds...")
            await asyncio.sleep(5)
            await interaction.channel.delete()
        except Exception as e:
            print(f"Admit button error at [{step}]: {e}")
            await interaction.followup.send(f"Admit Error at **{step}**: `{e}`", ephemeral=True)

    @ui.button(label="Deny", style=discord.ButtonStyle.danger, custom_id="deny_app")
    async def deny_button(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.defer()
        try:
            applicant_id = self.get_applicant_id(interaction.channel)
            member = interaction.guild.get_member(applicant_id)

            if member:
                try:
                    await member.send(f"Your application to **{interaction.guild.name}** has been **denied**.")
                except discord.Forbidden:
                    pass

            await interaction.followup.send(f"Application **denied** by {interaction.user.mention}. Closing channel in 5 seconds...")
            await asyncio.sleep(5)
            await interaction.channel.delete()
        except Exception as e:
            print(f"Deny button error: {e}")
            await interaction.followup.send(f"Deny Error: `{e}`", ephemeral=True)

@bot.tree.command(name="enlist", description="Post the server enlistment application panel in this channel.")
@app_commands.default_permissions(administrator=True)
async def enlist_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Server Enlistment",
        description="Click the button below to verify and fill out an application to join the server.",
        color=discord.Color.green()
    )
    await interaction.response.send_message(embed=embed, view=EnlistView())

@bot.tree.command(name="flightcode", description="Generate and post a new flight code right now.")
@app_commands.default_permissions(administrator=True)
async def flightcode_command(interaction: discord.Interaction):
    await interaction.response.send_message(build_flight_message())

@bot.tree.command(name="promote", description="Promote a member to the next rank and update their nickname header.")
@app_commands.describe(member="The member you want to promote")
async def promote_command(interaction: discord.Interaction, member: discord.Member):
    if member.id == interaction.user.id:
        await interaction.response.send_message("You cannot promote yourself.", ephemeral=True)
        return

    if member.bot:
        await interaction.response.send_message("You cannot promote a bot.", ephemeral=True)
        return

    guild = interaction.guild
    promoter_idx = get_rank_index(interaction.user)
    target_idx = get_rank_index(member)
    is_admin = interaction.user.guild_permissions.administrator

    if not is_admin:
        if promoter_idx == -1:
            await interaction.response.send_message("You do not hold a recognized rank to promote members.", ephemeral=True)
            return
        if promoter_idx <= target_idx:
            await interaction.response.send_message(
                f"You must hold a higher rank than **{member.display_name}** to promote them.",
                ephemeral=True
            )
            return

    if target_idx >= len(RANKS) - 1:
        await interaction.response.send_message(
            f"**{member.display_name}** is already at the highest rank (`{RANKS[-1][0]}`).",
            ephemeral=True
        )
        return

    next_idx = target_idx + 1
    new_role_name, new_header = RANKS[next_idx]
    old_role_name, _ = RANKS[target_idx] if target_idx >= 0 else (None, None)

    if not is_admin and next_idx >= promoter_idx:
        await interaction.response.send_message(
            f"You cannot promote someone to **{new_role_name}** because it is equal to or higher than your own rank.",
            ephemeral=True
        )
        return

    new_role = find_guild_rank_role(guild, new_role_name, new_header)
    if not new_role:
        await interaction.response.send_message(
            f"Setup Error: Could not find the role **`{new_role_name}`** in this server.",
            ephemeral=True
        )
        return

    old_rank_roles = []
    for r_name, r_head in RANKS:
        r_obj = find_guild_rank_role(guild, r_name, r_head)
        if r_obj and r_obj in member.roles and r_obj.id != new_role.id:
            old_rank_roles.append(r_obj)

    try:
        if old_rank_roles:
            await member.remove_roles(*old_rank_roles, reason=f"Promoted to {new_role_name} by {interaction.user}")
        await member.add_roles(new_role, reason=f"Promoted to {new_role_name} by {interaction.user}")
    except discord.Forbidden:
        await interaction.response.send_message(
            "Permission Error: Make sure my bot role is dragged **above** `CiC` in Server Settings > Roles and has **Manage Roles**.",
            ephemeral=True
        )
        return

    new_nick = format_nickname(member, new_header)
    nick_note = ""
    try:
        await member.edit(nick=new_nick)
    except discord.Forbidden:
        nick_note = "\n*(Note: Could not update nickname because they are the Server Owner or above my role.)*"

    embed = discord.Embed(
        title="Member Promoted",
        description=(
            f"**Member:** {member.mention}\n"
            f"**Previous Rank:** {old_role_name or 'None'}\n"
            f"**New Rank:** **{new_role_name}**\n"
            f"**New Nickname:** `{new_nick}`\n"
            f"**Promoted By:** {interaction.user.mention}{nick_note}"
        ),
        color=discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="demote", description="Demote a member to the previous rank and update their nickname header.")
@app_commands.describe(member="The member you want to demote")
async def demote_command(interaction: discord.Interaction, member: discord.Member):
    if member.id == interaction.user.id:
        await interaction.response.send_message("You cannot demote yourself.", ephemeral=True)
        return

    if member.bot:
        await interaction.response.send_message("You cannot demote a bot.", ephemeral=True)
        return

    guild = interaction.guild
    demoter = await resolve_member(guild, interaction.user)
    target = await resolve_member(guild, member)
    if not demoter or not target:
        await interaction.response.send_message("Could not verify member roles. Make sure Server Members Intent is enabled.", ephemeral=True)
        return

    # Admin override: Server Owner and Administrators bypass rank/group restrictions
    has_override = demoter.id == guild.owner_id or demoter.guild_permissions.administrator
    demoter_idx = get_rank_index(demoter)
    target_idx = get_rank_index(target)

    if not has_override:
        if demoter_idx == -1:
            await interaction.response.send_message("You do not hold a recognized rank to demote members.", ephemeral=True)
            return

        demoter_group, group_label = get_rank_group(demoter_idx)
        target_group, _ = get_rank_group(target_idx)

        if demoter_group <= target_group:
            await interaction.response.send_message(
                f"You cannot demote **{target.display_name}** because they are in your same group (**{group_label}**) or higher. You can only demote members in lower groups.",
                ephemeral=True
            )
            return

    if target_idx <= 0:
        current_label = RANKS[0][0] if target_idx == 0 else "no rank"
        await interaction.response.send_message(
            f"**{target.display_name}** cannot be demoted further (currently at `{current_label}`).",
            ephemeral=True
        )
        return

    prev_idx = target_idx - 1
    new_role_name, new_header = RANKS[prev_idx]
    old_role_name, _ = RANKS[target_idx]

    new_role = find_guild_rank_role(guild, new_role_name, new_header)
    if not new_role:
        await interaction.response.send_message(
            f"Setup Error: Could not find the role **`{new_role_name}`** in this server.",
            ephemeral=True
        )
        return

    old_rank_roles = []
    for r_name, r_head in RANKS:
        r_obj = find_guild_rank_role(guild, r_name, r_head)
        if r_obj and r_obj in target.roles and r_obj.id != new_role.id:
            old_rank_roles.append(r_obj)

    try:
        if old_rank_roles:
            await target.remove_roles(*old_rank_roles, reason=f"Demoted to {new_role_name} by {demoter}")
        await target.add_roles(new_role, reason=f"Demoted to {new_role_name} by {demoter}")
    except discord.Forbidden:
        await interaction.response.send_message(
            "Permission Error: Make sure my bot role is dragged **above** `CiC` in Server Settings > Roles and has **Manage Roles**.",
            ephemeral=True
        )
        return

    new_nick = format_nickname(target, new_header)
    nick_note = ""
    try:
        await target.edit(nick=new_nick)
    except discord.Forbidden:
        nick_note = "\n*(Note: Could not update nickname because they are the Server Owner or above my role.)*"

    embed = discord.Embed(
        title="Member Demoted",
        description=(
            f"**Member:** {target.mention}\n"
            f"**Previous Rank:** {old_role_name}\n"
            f"**New Rank:** **{new_role_name}**\n"
            f"**New Nickname:** `{new_nick}`\n"
            f"**Demoted By:** {demoter.mention}{nick_note}"
        ),
        color=discord.Color.red()
    )
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="squadron", description="Assign a member to a squadron slot and shift existing members down if needed.")
@app_commands.describe(
    user="The member to place into the squadron",
    squadron="The squadron to assign them to",
    number="The roster slot number (1 or higher)"
)
@app_commands.choices(squadron=[
    app_commands.Choice(name="Hanoi", value="Hanoi"),
    app_commands.Choice(name="Ryu", value="Ryu"),
    app_commands.Choice(name="Arashi", value="Arashi"),
    app_commands.Choice(name="Karasu", value="Karasu"),
])
@app_commands.default_permissions(manage_roles=True)
async def squadron_command(
    interaction: discord.Interaction,
    user: discord.Member,
    squadron: app_commands.Choice[str],
    number: app_commands.Range[int, 1, 50]
):
    guild = interaction.guild
    actor = guild.get_member(interaction.user.id)
    is_owner = interaction.user.id == guild.owner_id

    if not is_owner:
        if user.id == interaction.user.id:
            await interaction.response.send_message("You cannot change your own squadron slot.", ephemeral=True)
            return

        actor_idx = get_rank_index(actor)
        target_idx = get_rank_index(user)

        if actor_idx == -1:
            await interaction.response.send_message("You do not hold a recognized rank to manage squadrons.", ephemeral=True)
            return

        if actor_idx <= target_idx or actor.top_role.position <= user.top_role.position:
            await interaction.response.send_message(
                f"You cannot change **{user.display_name}**'s squadron because they are equal to or higher rank than you.",
                ephemeral=True
            )
            return

    squad_name = squadron.value
    squad_role = find_squadron_role(guild, squad_name)

    if not squad_role:
        await interaction.response.send_message(
            f"Setup Error: Could not find a role named **`{squad_name}`** in this server.",
            ephemeral=True
        )
        return

    # Swap squadron roles on the user
    old_squad_roles = []
    for s_name in SQUADRON_NAMES:
        r_obj = find_squadron_role(guild, s_name)
        if r_obj and r_obj in user.roles and r_obj.id != squad_role.id:
            old_squad_roles.append(r_obj)

    try:
        if old_squad_roles:
            await user.remove_roles(*old_squad_roles, reason=f"Assigned to {squad_name} by {interaction.user}")
        if squad_role not in user.roles:
            await user.add_roles(squad_role, reason=f"Assigned to {squad_name} by {interaction.user}")
    except discord.Forbidden:
        await interaction.response.send_message(
            f"Permission Error: Make sure my bot role is dragged **above** `{squad_name}` in Server Settings > Roles.",
            ephemeral=True
        )
        return

    # Update the roster and shift everyone at or below `number` down
    data = load_squadrons()
    for s_name in SQUADRON_NAMES:
        if s_name not in data:
            data[s_name] = []
        # Clear user from any previous slot or squadron
        for idx, entry in enumerate(data[s_name]):
            if entry and entry.get("id") == user.id:
                data[s_name][idx] = None
        # Trim trailing empty slots
        while data[s_name] and data[s_name][-1] is None:
            data[s_name].pop()

    roster = data[squad_name]
    target_idx = number - 1

    # Pad with empty slots (None) if assigning to a number higher than current list length
    while len(roster) <= target_idx:
        roster.append(None)

    if not is_owner and roster[target_idx] is not None:
        occupant_id = roster[target_idx]["id"]
        occupant = guild.get_member(occupant_id)
        if occupant and (get_rank_index(actor) <= get_rank_index(occupant) or actor.top_role.position <= occupant.top_role.position):
            await interaction.response.send_message(
                f"Slot **#{number}** in **{squad_name}** is currently held by **{occupant.display_name}**, who outranks you.",
                ephemeral=True
            )
            return

    new_entry = {"id": user.id, "name": user.display_name}
    if roster[target_idx] is None:
        # Slot is empty -> place directly at `number` without shifting anyone else
        roster[target_idx] = new_entry
    else:
        # Slot is occupied -> insert at `number` and shift everyone at/below down
        roster.insert(target_idx, new_entry)

    data[squad_name] = roster
    save_squadrons(data)

    # 1. Build embed roster
    roster_lines = []
    total_slots = max(6, len(roster))
    for idx in range(1, total_slots + 1):
        entry = roster[idx - 1] if idx <= len(roster) else None
        if entry:
            member_obj = guild.get_member(entry["id"])
            display = member_obj.mention if member_obj else entry["name"]
            roster_lines.append(f"**{idx}.** {display}")
        else:
            roster_lines.append(f"**{idx}.**")

    embed = discord.Embed(
        title=f"{squad_name} Squadron Roster",
        description="\n".join(roster_lines),
        color=discord.Color.teal()
    )
    embed.set_footer(text=f"Updated by {interaction.user.display_name}")

    target_channel_id = SQUADRON_CHANNELS.get(squad_name, 0)
    target_channel = guild.get_channel(target_channel_id) if target_channel_id else interaction.channel
    if not target_channel:
        target_channel = interaction.channel

    # 2. Send Message 1 (Announcement + Embed — sent only ONCE)
    await target_channel.send(
        content=f"{squad_role.mention} — {user.mention} has been assigned to **{squad_name} #{number}**!",
        embed=embed,
        allowed_mentions=discord.AllowedMentions(roles=True, users=True)
    )

    # 3. Send Message 2 (Callsign list H-1 through H-6)
    prefix = squad_name[0].upper()
    callsign_lines = [squad_role.mention]
    for idx in range(1, total_slots + 1):
        entry = roster[idx - 1] if idx <= len(roster) else None
        if entry:
            member_obj = guild.get_member(entry["id"])
            display = member_obj.mention if member_obj else entry["name"]
            callsign_lines.append(f"{prefix}-{idx}: {display}")
        else:
            callsign_lines.append(f"{prefix}-{idx}:")

    await target_channel.send(
        content="\n".join(callsign_lines),
        allowed_mentions=discord.AllowedMentions(roles=True, users=True)
    )

    await interaction.response.send_message(
        f"✅ Assigned {user.mention} to **{squad_name} #{number}** and updated {target_channel.mention}.",
        ephemeral=True
    )

    


@tasks.loop(hours=24)
async def daily_server_check():
    log_channel = bot.get_channel(SERVER_LOGS_CHANNEL_ID)
    if not log_channel:
        return

    tokens = load_tokens()
    if not tokens:
        return

    report_lines = []
    for user_id, info in tokens.items():
        guilds, _ = await fetch_user_guilds(info.get("access_token", ""))
        if guilds:
            info["guilds"] = guilds
            save_user_token(user_id, info)
        else:
            guilds = info.get("guilds", [])

        report_lines.append(f"- **{info.get('username', user_id)}** (`{user_id}`): {', '.join(guilds) if guilds else 'None'}")

    embed = discord.Embed(
        title="Daily Member Full-Server Report",
        description="\n".join(report_lines)[:4000],
        color=discord.Color.orange(),
        timestamp=discord.utils.utcnow()
    )
    await log_channel.send(embed=embed)

@daily_server_check.before_loop
async def before_daily_server_check():
    await bot.wait_until_ready()

@tasks.loop(time=datetime.time(hour=0, minute=0, tzinfo=TIMEZONE))
async def daily_midnight_check():
    if datetime.datetime.now(TIMEZONE).weekday() != 0:
        return

    channel = bot.get_channel(FLIGHT_CHANNEL_ID)
    if not channel:
        try:
            channel = await bot.fetch_channel(FLIGHT_CHANNEL_ID)
        except Exception as e:
            print(f"Could not find flight channel {FLIGHT_CHANNEL_ID}: {e}")
            return

    await channel.send(build_flight_message())

@daily_midnight_check.before_loop
async def before_daily_midnight_check():
    await bot.wait_until_ready()
@bot.command()
@commands.has_permissions(administrator=True)
async def sync(ctx):
    synced = await bot.tree.sync()
    await ctx.send(f"Synced {len(synced)} slash commands.")

def check_spam(user_id: int, text: str) -> str | None:
    """Checks for a word/phrase repeated >3 times in one message OR >3 rapid-fire duplicate messages in 15s."""
    cleaned = re.sub(r"[^\w\s]", "", text.lower()).strip()
    if not cleaned:
        return None

    # 1. Rapid-fire check: same message sent >3 times (4+ times) within 15 seconds
    now = time.time()
    history = RECENT_MESSAGES.setdefault(user_id, deque())
    history.append((cleaned, now))
    while history and now - history[0][1] > 15:
        history.popleft()

    same_msg_count = sum(1 for msg, _ in history if msg == cleaned)
    if same_msg_count > 3:
        history.clear()
        return f"rapid-fire '{text[:40]}'"

    # 2. Single-message check: word or phrase repeated >3 times (4+ times)
    words = cleaned.split()
    if len(words) >= 4:
        for word, count in Counter(words).items():
            if count > 3:
                return word

        max_phrase_len = min(6, len(words) // 4)
        for size in range(2, max_phrase_len + 1):
            phrases = [" ".join(words[i:i + size]) for i in range(len(words) - size + 1)]
            for phrase, count in Counter(phrases).items():
                if count > 3:
                    return phrase

    return None

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    await bot.process_commands(message)

    # Allow spamming inside #spam
    if SPAM_CHANNEL_ID and message.channel.id == SPAM_CHANNEL_ID:
        return

    # Admin override: Server Owner and Administrators bypass anti-spam completely
    if message.author.id == message.guild.owner_id or message.author.guild_permissions.administrator:
        return

    spam_reason = check_spam(message.author.id, message.content)
    if not spam_reason:
        return

    try:
        await message.delete()
    except discord.Forbidden:
        print(f"Missing Manage Messages permission to delete spam from {message.author}")

    spam_channel_mention = f"<#{SPAM_CHANNEL_ID}>" if SPAM_CHANNEL_ID else "#spam"
    user_id = message.author.id
    warnings = SPAM_WARNINGS.get(user_id, 0) + 1
    SPAM_WARNINGS[user_id] = warnings

    if warnings == 1:
        try:
            await message.author.send(
                f"⚠️ Please do not spam in **{message.guild.name}**. Only spam in {spam_channel_mention}."
            )
        except discord.Forbidden:
            await message.channel.send(
                f"⚠️ {message.author.mention}, please only spam in {spam_channel_mention}.",
                delete_after=8
            )
    else:
        SPAM_WARNINGS[user_id] = 0
        timed_out = False
        try:
            until = discord.utils.utcnow() + datetime.timedelta(minutes=5)
            await message.author.timeout(until, reason=f"Repeated spam ({spam_reason}) outside #spam")
            timed_out = True
        except discord.Forbidden:
            print(f"Cannot timeout {message.author} (missing Moderate Members or target outranks bot)")

        try:
            await message.author.send(
                f"🔇 You have been **timed out for 5 minutes** in **{message.guild.name}** because you continued spamming outside {spam_channel_mention}."
            )
        except discord.Forbidden:
            pass

        admin_channel = message.guild.get_channel(ADMIN_CHAT_CHANNEL_ID) if ADMIN_CHAT_CHANNEL_ID else None
        if admin_channel:
            status_text = "Timed out for **5 minutes**" if timed_out else "Attempted 5-minute timeout (missing permission/higher role)"
            embed = discord.Embed(
                title="Spam Timeout Issued",
                description=(
                    f"**User:** {message.author.mention} (`{message.author.id}`)\n"
                    f"**Channel:** {message.channel.mention}\n"
                    f"**Trigger:** `{spam_reason}`\n"
                    f"**Action:** {status_text}"
                ),
                color=discord.Color.red(),
                timestamp=discord.utils.utcnow()
            )
            await admin_channel.send(embed=embed)


bot.run(TOKEN)
