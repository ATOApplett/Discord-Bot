import os
import discord
import duel
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")


class MyBot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        if GUILD_ID:
            guild = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)  # replaces the server's old command list
        else:
            await self.tree.sync()

    async def on_ready(self):
        print(f"Logged in as {self.user} (ID: {self.user.id})")


bot = MyBot()


# ---------- Nickname commands ----------

@bot.tree.command(name="rename", description="Change a member's nickname")
@app_commands.describe(
    member="The person to rename",
    nickname="The new nickname",
)
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_nicknames=True)
async def nick(
    interaction: discord.Interaction,
    member: discord.Member,
    nickname: str,
):
    if nickname.strip() == "":
        await interaction.response.send_message("wrong argument", ephemeral=True)
        return

    if len(nickname) > 32:
        await interaction.response.send_message(
            "Nicknames can be 32 characters at most.", ephemeral=True
        )
        return

    try:
        await member.edit(nick=nickname, reason=f"Changed by {interaction.user}")
    except discord.Forbidden:
        await interaction.response.send_message(
            "I can't rename that person. Their top role is higher than mine, "
            "or they own the server.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Changed {member.mention}'s nickname to **{nickname}**."
    )


@bot.tree.command(name="resetnick", description="Reset a member's nickname")
@app_commands.describe(member="The person whose nickname to reset")
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_nicknames=True)
async def resetnick(interaction: discord.Interaction, member: discord.Member):
    try:
        await member.edit(nick=None, reason=f"Reset by {interaction.user}")
    except discord.Forbidden:
        await interaction.response.send_message(
            "I can't rename that person. Their top role is higher than mine, "
            "or they own the server.",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Reset {member.mention}'s nickname."
    )


# One shared error handler, used by both commands
async def nickname_permission_error(interaction: discord.Interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message(
            "You need the **Manage Nicknames** permission to use this.",
            ephemeral=True,
        )
    else:
        raise error

nick.error(nickname_permission_error)
resetnick.error(nickname_permission_error)

duel.setup(bot)

bot.run(TOKEN)