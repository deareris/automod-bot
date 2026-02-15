import discord
from discord.ext import commands
import os
from dotenv import load_dotenv

load_dotenv()
token = os.getenv('TOKEN')

intents = discord.Intents.all()
bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

STATUS = "テスト中"

@bot.event
async def setup_hook():
    for filename in os.listdir("./cogs"):
        if filename.endswith(".py") and not filename.startswith("__"):
            await bot.load_extension(f"cogs.{filename[:-3]}")
    await bot.tree.sync()

@bot.event
async def on_ready():
    print("Bot startup complete.")
    await bot.change_presence(activity=discord.Game(name=STATUS), status=discord.Status.idle)

bot.run(token)
