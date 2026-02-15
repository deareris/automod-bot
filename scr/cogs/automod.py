import discord
from discord import app_commands
from discord.ext import commands
from collections import defaultdict
import time
from datetime import datetime, timedelta, timezone
import json
import os
from typing import Optional
import re

SETTINGS_FILE = "automod.json"
DEFAULT_TIMEOUT_MINUTES = 10
DEFAULT_SPAM_COUNT = 5
DEFAULT_SPAM_WINDOW = 5.0
JST = timezone(timedelta(hours=+9))


def _load_settings():
    if not os.path.exists(SETTINGS_FILE):
        return {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, FileNotFoundError):
        return {}


def _save_settings(data):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def _get_guild_settings(guild_id: str) -> dict:
    settings = _load_settings()
    return settings.get(guild_id, {})


def _update_guild_settings(guild_id: str, updates: dict):
    settings = _load_settings()
    if guild_id not in settings:
        settings[guild_id] = {}
    settings[guild_id].update(updates)
    _save_settings(settings)


class SpamSettingsModal(discord.ui.Modal, title="スパム設定"):
    spam_count = discord.ui.TextInput(
        label="スパムにする回数",
        placeholder="デフォルトは5回",
        default="5",
        max_length=3,
        required=True
    )
    spam_window = discord.ui.TextInput(
        label="検出する時間",
        placeholder="デフォルトは5秒",
        default="5.0",
        max_length=5,
        required=True
    )

    def __init__(self, guild_id: str):
        super().__init__()
        self.guild_id = guild_id
        gs = _get_guild_settings(guild_id)
        self.spam_count.default = str(gs.get("spam_count", DEFAULT_SPAM_COUNT))
        self.spam_window.default = str(gs.get("spam_window", DEFAULT_SPAM_WINDOW))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            count = int(self.spam_count.value)
            window = float(self.spam_window.value)
            if count < 1 or window < 1.0:
                raise ValueError
        except ValueError:
            await interaction.response.send_message(
                "数字入れようね",
                ephemeral=True
            )
            return

        _update_guild_settings(self.guild_id, {"spam_count": count, "spam_window": window})
        await interaction.response.send_message(
            f"更新完了！\nスパムにする回数: **{count}回** / 検出時間: **{window}秒**",
            ephemeral=True
        )


class TimeoutSettingsModal(discord.ui.Modal, title="タイムアウト時間設定"):
    timeout_duration = discord.ui.TextInput(
        label="タイムアウト時間",
        placeholder="分単位(デフォルトは10分)",
        default="10",
        max_length=5,
        required=True
    )

    def __init__(self, guild_id: str):
        super().__init__()
        self.guild_id = guild_id
        gs = _get_guild_settings(guild_id)
        self.timeout_duration.default = str(gs.get("timeout_duration", DEFAULT_TIMEOUT_MINUTES))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            duration = int(self.timeout_duration.value)
            if duration < 1 or duration > 10080:
                raise ValueError
        except ValueError:
            await interaction.response.send_message(
                "数字入れようね(max10080分)",
                ephemeral=True
            )
            return

        _update_guild_settings(self.guild_id, {"timeout_duration": duration})
        await interaction.response.send_message(
            f"タイムアウト時間を **{duration}分** に設定したよ！",
            ephemeral=True
        )


class NGWordAddModal(discord.ui.Modal, title="add_ngword"):
    words = discord.ui.TextInput(
        label="追加したいngword(複数追加は改行してね！)",
        style=discord.TextStyle.paragraph,
        placeholder="ngword1",
        max_length=1000,
        required=True
    )

    def __init__(self, guild_id: str):
        super().__init__()
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        new_words = [w.strip() for w in self.words.value.split("\n") if w.strip()]
        if not new_words:
            await interaction.response.send_message("追加するngwordがないよ！", ephemeral=True)
            return

        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        if "ng_words" not in settings[self.guild_id]:
            settings[self.guild_id]["ng_words"] = []

        existing = set(settings[self.guild_id]["ng_words"])
        added = []
        for word in new_words:
            if word not in existing:
                settings[self.guild_id]["ng_words"].append(word)
                added.append(word)

        _save_settings(settings)

        if added:
            await interaction.response.send_message(
                f"ngwordを追加したよ！:\n```\n" + "\n".join(added) + "\n```",
                ephemeral=True
            )
        else:
            await interaction.response.send_message("もう登録してあるよ。", ephemeral=True)

class ChannelSelectView(discord.ui.View):
    def __init__(self, guild_id: str):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    @discord.ui.select(cls=discord.ui.ChannelSelect, placeholder="チャンネルを選択", min_values=1, max_values=1)
    async def channel_select(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        self.selected_channel = select.values[0]
        await interaction.response.defer()

    @discord.ui.button(label="除外に追加する", style=discord.ButtonStyle.green, row=1)
    async def add_channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not hasattr(self, "selected_channel"):
            await interaction.response.send_message("チャンネルを選択してね。", ephemeral=True)
            return

        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        if "excluded_channels" not in settings[self.guild_id]:
            settings[self.guild_id]["excluded_channels"] = []

        channel_id = self.selected_channel.id
        if channel_id in settings[self.guild_id]["excluded_channels"]:
            await interaction.response.send_message("もう除外リストにあるよ。", ephemeral=True)
            return

        settings[self.guild_id]["excluded_channels"].append(channel_id)
        _save_settings(settings)
        await interaction.response.send_message(f"<#{channel_id}> を除外リストに追加したよ！", ephemeral=True)

    @discord.ui.button(label="除外から削除", style=discord.ButtonStyle.red, row=1)
    async def remove_channel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not hasattr(self, "selected_channel"):
            await interaction.response.send_message("チャンネルを選択してね。", ephemeral=True)
            return

        settings = _load_settings()
        gs = settings.get(self.guild_id, {})
        channel_id = self.selected_channel.id

        if channel_id not in gs.get("excluded_channels", []):
            await interaction.response.send_message("そもそも除外リストにないよ。", ephemeral=True)
            return

        settings[self.guild_id]["excluded_channels"].remove(channel_id)
        _save_settings(settings)
        await interaction.response.send_message(f"<#{channel_id}> を除外リストから削除したよ！", ephemeral=True)

    @discord.ui.button(label="戻る", style=discord.ButtonStyle.secondary, row=1)
    async def go_back(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class RoleSelectView(discord.ui.View):
    def __init__(self, guild_id: str):
        super().__init__(timeout=180)
        self.guild_id = guild_id

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="ロールを選択", min_values=1, max_values=1)
    async def role_select(self, interaction: discord.Interaction, select: discord.ui.RoleSelect):
        self.selected_role = select.values[0]
        await interaction.response.defer()

    @discord.ui.button(label="除外に追加", style=discord.ButtonStyle.green, row=1)
    async def add_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not hasattr(self, "selected_role"):
            await interaction.response.send_message("ロールを選択してね。", ephemeral=True)
            return

        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        if "excluded_roles" not in settings[self.guild_id]:
            settings[self.guild_id]["excluded_roles"] = []

        role_id = self.selected_role.id
        if role_id in settings[self.guild_id]["excluded_roles"]:
            await interaction.response.send_message("もう除外リストにあるよ。", ephemeral=True)
            return

        settings[self.guild_id]["excluded_roles"].append(role_id)
        _save_settings(settings)
        await interaction.response.send_message(f"<@&{role_id}> を除外リストに追加したよ！", ephemeral=True)

    @discord.ui.button(label="除外から削除", style=discord.ButtonStyle.red, row=1)
    async def remove_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not hasattr(self, "selected_role"):
            await interaction.response.send_message("ロールを選択してね。", ephemeral=True)
            return

        settings = _load_settings()
        gs = settings.get(self.guild_id, {})
        role_id = self.selected_role.id

        if role_id not in gs.get("excluded_roles", []):
            await interaction.response.send_message("そもそも除外リストにないよ。", ephemeral=True)
            return

        settings[self.guild_id]["excluded_roles"].remove(role_id)
        _save_settings(settings)
        await interaction.response.send_message(f"<@&{role_id}> を除外リストから削除したよ！", ephemeral=True)

    @discord.ui.button(label="戻る", style=discord.ButtonStyle.secondary, row=1)
    async def go_back(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class NGWordDeleteSelect(discord.ui.Select):
    def __init__(self, guild_id: str, ng_words: list):
        self.guild_id = guild_id
        options = [
            discord.SelectOption(label=word[:100], value=word[:100])
            for word in ng_words[:25]
        ]
        super().__init__(placeholder="削除するngwordを選択", options=options, min_values=1, max_values=min(len(options), 25))

    async def callback(self, interaction: discord.Interaction):
        settings = _load_settings()
        gs = settings.get(self.guild_id, {})
        ng_words = gs.get("ng_words", [])

        removed = []
        for word in self.values:
            if word in ng_words:
                ng_words.remove(word)
                removed.append(word)

        settings[self.guild_id]["ng_words"] = ng_words
        _save_settings(settings)

        if removed:
            await interaction.response.send_message(
                f"以下のngwordを削除したよ！:\n```\n" + "\n".join(removed) + "\n```",
                ephemeral=True
            )
        else:
            await interaction.response.send_message("ngwordがないよ。", ephemeral=True)


class NGWordManageView(discord.ui.View):
    def __init__(self, guild_id: str):
        super().__init__(timeout=180)
        self.guild_id = guild_id

        gs = _get_guild_settings(guild_id)
        ng_words = gs.get("ng_words", [])
        if ng_words:
            self.add_item(NGWordDeleteSelect(guild_id, ng_words))

    @discord.ui.button(label="ngword追加", style=discord.ButtonStyle.green, row=1)
    async def add_ngword(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(NGWordAddModal(self.guild_id))

    @discord.ui.button(label="戻る", style=discord.ButtonStyle.secondary, row=1)
    async def go_back(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


class SettingsCategorySelect(discord.ui.Select):
    def __init__(self, guild_id: str):
        self.guild_id = guild_id
        options = [
            discord.SelectOption(label="スパム設定", value="spam_settings", description="スパムの設定"),
            discord.SelectOption(label="タイムアウト設定", value="timeout_settings", description="タイムアウトの設定"),
            discord.SelectOption(label="除外チャンネル設定", value="channel_manage", description="除外チャンネルの設定"),
            discord.SelectOption(label="除外ロール設定", value="role_manage", description="除外ロールの設定"),
            discord.SelectOption(label="ngword設定", value="ngword_manage", description="ngwordの設定"),
        ]
        super().__init__(placeholder="設定するカテゴリを選択", options=options)

    async def callback(self, interaction: discord.Interaction):
        if self.values[0] == "spam_settings":
            await interaction.response.send_modal(SpamSettingsModal(self.guild_id))
        elif self.values[0] == "timeout_settings":
            await interaction.response.send_modal(TimeoutSettingsModal(self.guild_id))
        elif self.values[0] == "channel_manage":
            gs = _get_guild_settings(self.guild_id)
            excluded = gs.get("excluded_channels", [])
            desc = "現在の除外チャンネル:\n" + (
                "\n".join([f"<#{ch}>" for ch in excluded]) if excluded else "なし"
            )
            embed = discord.Embed(title="除外チャンネル設定", description=desc, color=discord.Color.blue())
            await interaction.response.edit_message(embed=embed, view=ChannelSelectView(self.guild_id))
        elif self.values[0] == "role_manage":
            gs = _get_guild_settings(self.guild_id)
            excluded = gs.get("excluded_roles", [])
            desc = "現在の除外ロール:\n" + (
                "\n".join([f"<@&{r}>" for r in excluded]) if excluded else "なし"
            )
            embed = discord.Embed(title="除外ロール設定", description=desc, color=discord.Color.blue())
            await interaction.response.edit_message(embed=embed, view=RoleSelectView(self.guild_id))
        elif self.values[0] == "ngword_manage":
            gs = _get_guild_settings(self.guild_id)
            ng_words = gs.get("ng_words", [])
            desc = "現在のngword:\n" + (
                "```\n" + "\n".join(ng_words[:50]) + "\n```" if ng_words else "なし"
            )
            if len(ng_words) > 50:
                desc += f"\n...他 {len(ng_words) - 50} 件"
            embed = discord.Embed(title="ngword設定", description=desc, color=discord.Color.red())
            await interaction.response.edit_message(embed=embed, view=NGWordManageView(self.guild_id))


class AutoModSettingsView(discord.ui.View):
    def __init__(self, guild_id: str):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.add_item(SettingsCategorySelect(guild_id))

    @discord.ui.button(label="スパム", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_spam(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        current = settings[self.guild_id].get("spam", False)
        settings[self.guild_id]["spam"] = not current
        _save_settings(settings)

        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)

    @discord.ui.button(label="招待リンク", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_invite(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        current = settings[self.guild_id].get("invite_links", False)
        settings[self.guild_id]["invite_links"] = not current
        _save_settings(settings)

        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)

    @discord.ui.button(label="メンション", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_mentions(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        current = settings[self.guild_id].get("mentions", False)
        settings[self.guild_id]["mentions"] = not current
        _save_settings(settings)

        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)

    @discord.ui.button(label="ngword", style=discord.ButtonStyle.secondary, row=1)
    async def toggle_ngwords(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = _load_settings()
        if self.guild_id not in settings:
            settings[self.guild_id] = {}
        current = settings[self.guild_id].get("ng_words_enabled", False)
        settings[self.guild_id]["ng_words_enabled"] = not current
        _save_settings(settings)

        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)

    @discord.ui.button(label="更新", style=discord.ButtonStyle.primary, row=2)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed, view = create_settings_panel(interaction.guild, self.guild_id)
        await interaction.response.edit_message(embed=embed, view=view)


def create_settings_panel(guild: discord.Guild, guild_id: str):
    gs = _get_guild_settings(guild_id)

    spam_status = "ON" if gs.get("spam", False) else "OFF"
    invite_status = "ON" if gs.get("invite_links", False) else "OFF"
    mentions_status = "ON" if gs.get("mentions", False) else "OFF"
    ngwords_status = "ON" if gs.get("ng_words_enabled", False) else "OFF"

    spam_count = gs.get("spam_count", DEFAULT_SPAM_COUNT)
    spam_window = gs.get("spam_window", DEFAULT_SPAM_WINDOW)
    timeout_duration = gs.get("timeout_duration", DEFAULT_TIMEOUT_MINUTES)

    excluded_channels = gs.get("excluded_channels", [])
    excluded_roles = gs.get("excluded_roles", [])
    ng_words = gs.get("ng_words", [])

    embed = discord.Embed(
        title="automod設定パネル",
        description="ボタンで機能の有効・無効の切り替え、セレクトメニューで詳細設定ができるよ！",
        color=0x32cd32
    )

    embed.add_field(
        name="検出機能",
        value=f"スパム: {spam_status}\n招待リンク: {invite_status}\nメンション: {mentions_status}\nngword: {ngwords_status}",
        inline=True
    )

    embed.add_field(
        name="スパム設定",
        value=f"検出回数: **{spam_count}回**\n時間枠: **{spam_window}秒**",
        inline=True
    )

    embed.add_field(
        name="タイムアウト",
        value=f"**{timeout_duration}分**",
        inline=True
    )

    channel_text = ", ".join([f"<#{ch}>" for ch in excluded_channels[:5]]) if excluded_channels else "なし"
    if len(excluded_channels) > 5:
        channel_text += f" 他{len(excluded_channels) - 5}件"

    role_text = ", ".join([f"<@&{r}>" for r in excluded_roles[:5]]) if excluded_roles else "なし"
    if len(excluded_roles) > 5:
        role_text += f" 他{len(excluded_roles) - 5}件"

    embed.add_field(name="除外チャンネル", value=channel_text, inline=True)
    embed.add_field(name="除外ロール", value=role_text, inline=True)
    embed.add_field(name="ngword数", value=f"**{len(ng_words)}件**", inline=True)

    view = AutoModSettingsView(guild_id)

    gs = _get_guild_settings(guild_id)
    view.children[1].style = discord.ButtonStyle.green if gs.get("spam", False) else discord.ButtonStyle.secondary
    view.children[2].style = discord.ButtonStyle.green if gs.get("invite_links", False) else discord.ButtonStyle.secondary
    view.children[3].style = discord.ButtonStyle.green if gs.get("mentions", False) else discord.ButtonStyle.secondary
    view.children[4].style = discord.ButtonStyle.green if gs.get("ng_words_enabled", False) else discord.ButtonStyle.secondary

    return embed, view


class ModActionView(discord.ui.View):
    def __init__(self, target_user_id: int):
        super().__init__(timeout=None)
        self.target_user_id = target_user_id
        self.children[0].custom_id = f"untimeout:{self.target_user_id}"
        self.children[1].custom_id = f"ban:{self.target_user_id}"

    @discord.ui.button(label="タイムアウト解除", style=discord.ButtonStyle.green, custom_id="untimeout_placeholder")
    async def untimeout(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.moderate_members:
            await interaction.response.send_message("権限がないよ。", ephemeral=True)
            return
        try:
            target_user = await interaction.guild.fetch_member(self.target_user_id)
        except discord.NotFound:
            await interaction.response.send_message("対象のユーザーが見つからないよ。", ephemeral=True)
            return
        try:
            await target_user.timeout(None)
            new_view = discord.ui.View(timeout=None)
            new_view.add_item(discord.ui.Button(label="タイムアウト解除済み", style=discord.ButtonStyle.secondary, disabled=True))
            await interaction.response.edit_message(view=new_view)
            await interaction.followup.send("タイムアウトを解除したよ。", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(str(e), ephemeral=True)

    @discord.ui.button(label="BAN", style=discord.ButtonStyle.danger, custom_id="ban_placeholder")
    async def ban(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.ban_members:
            await interaction.response.send_message("権限がないよ。", ephemeral=True)
            return
        try:
            target_user = await interaction.guild.fetch_member(self.target_user_id)
        except discord.NotFound:
            await interaction.response.send_message("対象のユーザーが見つからないよ。", ephemeral=True)
            return
        try:
            await interaction.guild.ban(target_user)
            new_view = discord.ui.View(timeout=None)
            new_view.add_item(discord.ui.Button(label="BAN済み", style=discord.ButtonStyle.secondary, disabled=True))
            await interaction.response.edit_message(view=new_view)
            await interaction.followup.send("ユーザーをBANしたよ。", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(str(e), ephemeral=True)

class AutoMod(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.user_message_timestamps = defaultdict(list)
        self.invite_pattern = re.compile(
            r"(?:https?://)?(?:www\.)?(?:discord\.(?:gg|io|me|li)|discordapp\.com/invite)/[a-zA-Z0-9-]{2,}"
        )

    @app_commands.command(name="setting_panel", description="automod設定パネル")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def automod_settings(self, interaction: discord.Interaction):
        guild_id = str(interaction.guild.id)
        embed, view = create_settings_panel(interaction.guild, guild_id)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or message.author.guild_permissions.administrator:
            return

        settings = _load_settings()
        guild_settings = settings.get(str(message.guild.id), {})

        excluded_channels = guild_settings.get("excluded_channels", [])
        if message.channel.id in excluded_channels:
            return

        excluded_roles = guild_settings.get("excluded_roles", [])
        user_role_ids = [role.id for role in message.author.roles]
        if any(role_id in excluded_roles for role_id in user_role_ids):
            return

        async def handle_violation(reason: str):
            timestamp = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
            duration_minutes = guild_settings.get("timeout_duration", DEFAULT_TIMEOUT_MINUTES)

            try:
                await message.delete()
                await message.author.timeout(timedelta(minutes=duration_minutes), reason=reason)
                embed = discord.Embed(
                    title="automod",
                    description=f"{reason}を検出したよ",
                    color=discord.Color.red()
                )
                embed.add_field(name="ユーザー", value=f"{message.author.mention} ({message.author.id})", inline=False)
                embed.add_field(name="処理", value=f"{duration_minutes}分間のタイムアウト付与", inline=False)
                embed.set_footer(text=f"検知日時: {timestamp}")
                view = ModActionView(target_user_id=message.author.id)
                await message.channel.send(embed=embed, view=view)
            except discord.Forbidden:
                pass
            except Exception:
                pass

        if guild_settings.get("invite_links", False) and self.invite_pattern.search(message.content):
            await handle_violation("招待リンク")
            return

        if guild_settings.get("mentions", False) and ("@everyone" in message.content or "@here" in message.content):
            await handle_violation("メンション")
            return

        if guild_settings.get("ng_words_enabled", False):
            ng_words = guild_settings.get("ng_words", [])
            content_lower = message.content.lower()
            for word in ng_words:
                if word.lower() in content_lower:
                    await handle_violation(f"ngword「{word}」")
                    return

        if guild_settings.get("spam", False):
            author_id = message.author.id
            current_time = time.time()
            spam_window = guild_settings.get("spam_window", DEFAULT_SPAM_WINDOW)
            spam_count = guild_settings.get("spam_count", DEFAULT_SPAM_COUNT)

            self.user_message_timestamps[author_id] = [
                t for t in self.user_message_timestamps[author_id]
                if current_time - t < spam_window
            ]
            self.user_message_timestamps[author_id].append(current_time)

            if len(self.user_message_timestamps[author_id]) > spam_count:
                await handle_violation("スパム")
                self.user_message_timestamps[author_id] = []

async def setup(bot: commands.Bot):
    await bot.add_cog(AutoMod(bot))

