import os
import datetime
import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
SITE_API_URL = os.getenv("SITE_API_URL", "").rstrip("/")
BOT_API_SECRET = os.getenv("BOT_API_SECRET", "")

class LogBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.guilds = True
        intents.voice_states = True
        super().__init__(command_prefix="!", intents=intents)
        self.http_session: aiohttp.ClientSession | None = None
        self.config_cache: dict[int, dict[str, int | None]] = {}

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession()
        if SITE_API_URL and BOT_API_SECRET:
            print(f"API configured: {SITE_API_URL}")
        else:
            print("SITE_API_URL or BOT_API_SECRET not set")
        await self.tree.sync()

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    def _headers(self) -> dict[str, str]:
        return {"X-Bot-Secret": BOT_API_SECRET}

    async def get_guild_config(self, guild_id: int) -> dict[str, int | None]:
        if guild_id in self.config_cache:
            return self.config_cache[guild_id]

        default_cfg = {
            "all_logs": None,
            "user_logs": None,
            "voice_logs": None,
            "text_logs": None,
            "mod_logs": None,
            "manager_logs": None,
        }

        if not self.http_session or not SITE_API_URL or not BOT_API_SECRET:
            return default_cfg

        url = f"{SITE_API_URL}/api/bot/config/{guild_id}"
        try:
            async with self.http_session.get(url, headers=self._headers(), timeout=5) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    cfg = {k: (int(v) if v else None) for k, v in default_cfg.items()}
                    for k in default_cfg:
                        if data.get(k):
                            cfg[k] = int(data[k])
                    self.config_cache[guild_id] = cfg
                    return cfg
                else:
                    print(f"API GET {url} status {resp.status}")
        except Exception as e:
            print(f"API GET error ({url}): {e}")

        self.config_cache[guild_id] = default_cfg
        return default_cfg

    async def update_guild_channel(self, guild_id: int, category: str, channel_id: int | None):
        allowed = {"all_logs", "user_logs", "voice_logs", "text_logs", "mod_logs", "manager_logs"}
        if category not in allowed:
            return

        cfg = await self.get_guild_config(guild_id)
        cfg[category] = channel_id
        self.config_cache[guild_id] = cfg

        if not self.http_session or not SITE_API_URL or not BOT_API_SECRET:
            return

        url = f"{SITE_API_URL}/api/bot/config/{guild_id}"
        try:
            async with self.http_session.post(
                url,
                headers=self._headers(),
                json=cfg,
                timeout=5
            ) as resp:
                if resp.status != 200:
                    print(f"API POST {url} status {resp.status}")
        except Exception as e:
            print(f"API POST error ({url}): {e}")

    async def send_log(self, guild: discord.Guild, category: str, embed: discord.Embed):
        cfg = await self.get_guild_config(guild.id)
        targets = set()

        if cfg.get(category):
            targets.add(cfg[category])
        if cfg.get("all_logs"):
            targets.add(cfg["all_logs"])

        for cid in targets:
            channel = guild.get_channel(cid)
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send(embed=embed)
                except discord.Forbidden:
                    pass
                except Exception:
                    pass

bot = LogBot()

@bot.tree.command(name="set_log", description="Быстро привязать канал для категории логов")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.describe(category="Категория логов", channel="Канал (оставь пустым, чтобы отключить)")
@app_commands.choices(category=[
    app_commands.Choice(name="Все логи (общий канал)", value="all_logs"),
    app_commands.Choice(name="Участники (входы, выходы, ники)", value="user_logs"),
    app_commands.Choice(name="Голосовые каналы", value="voice_logs"),
    app_commands.Choice(name="Сообщения (удаление/изменение)", value="text_logs"),
    app_commands.Choice(name="Модерация (роли, баны, кики, муты)", value="mod_logs"),
    app_commands.Choice(name="Управление (каналы, роли, вебхуки, инвайты)", value="manager_logs"),
])
async def set_log(
    interaction: discord.Interaction,
    category: app_commands.Choice[str],
    channel: discord.TextChannel | None = None
):
    await bot.update_guild_channel(
        interaction.guild_id,
        category.value,
        channel.id if channel else None
    )
    if channel:
        await interaction.response.send_message(
            f"✅ Категория **{category.name}** теперь отправляется в {channel.mention}.",
            ephemeral=True
        )
    else:
        await interaction.response.send_message(
            f"🔕 Категория **{category.name}** отключена.",
            ephemeral=True
        )

@bot.tree.command(name="reload_config", description="Сбросить кэш настроек этого сервера")
@app_commands.checks.has_permissions(administrator=True)
async def reload_config(interaction: discord.Interaction):
    bot.config_cache.pop(interaction.guild_id, None)
    await bot.get_guild_config(interaction.guild_id)
    await interaction.response.send_message("🔄 Настройки сервера обновлены.", ephemeral=True)

@bot.event
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
    if member.bot:
        return
    now = datetime.datetime.now(datetime.timezone.utc)

    if before.channel is None and after.channel is not None:
        embed = discord.Embed(
            title="🔊 Подключение к голосовому каналу",
            description=f"Пользователь {member.mention} зашёл в {after.channel.mention}",
            color=discord.Color.green(),
            timestamp=now
        )
        await bot.send_log(member.guild, "voice_logs", embed)

    elif before.channel is not None and after.channel is None:
        embed = discord.Embed(
            title="🔇 Выход из голосового канала",
            description=f"Пользователь {member.mention} вышел из {before.channel.mention}",
            color=discord.Color.red(),
            timestamp=now
        )
        await bot.send_log(member.guild, "voice_logs", embed)

    elif before.channel != after.channel:
        embed = discord.Embed(
            title="🔀 Перемещение между каналами",
            description=(
                f"Пользователь {member.mention}\n"
                f"**Из:** {before.channel.mention}\n"
                f"**В:** {after.channel.mention}"
            ),
            color=discord.Color.blue(),
            timestamp=now
        )
        await bot.send_log(member.guild, "voice_logs", embed)

@bot.event
async def on_message_delete(message: discord.Message):
    if not message.guild or (message.author and message.author.bot):
        return

    content = message.content or "*[Пусто / вложение]*"
    author_text = f"{message.author.mention} (`{message.author.id}`)" if message.author else "Неизвестно"
    embed = discord.Embed(
        title="🗑️ Удаление сообщения",
        description=(
            f"**Автор:** {author_text}\n"
            f"**Канал:** {message.channel.mention}\n"
            f"**Содержимое:**\n{content[:1000]}"
        ),
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(message.guild, "text_logs", embed)

@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message):
    if not before.guild or before.author.bot or before.content == after.content:
        return

    embed = discord.Embed(
        title="✏️ Изменение сообщения",
        description=(
            f"**Автор:** {before.author.mention}\n"
            f"**Канал:** {before.channel.mention} ([Перейти]({after.jump_url}))\n\n"
            f"**Было:**\n{before.content[:500] or '*[Пусто]*'}\n\n"
            f"**Стало:**\n{after.content[:500] or '*[Пусто]*'}"
        ),
        color=discord.Color.orange(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(before.guild, "text_logs", embed)

@bot.event
async def on_member_join(member: discord.Member):
    embed = discord.Embed(
        title="📥 Участник присоединился к серверу",
        description=(
            f"**Пользователь:** {member.mention} (`{member.id}`)\n"
            f"**Аккаунт создан:** {discord.utils.format_dt(member.created_at, style='R')}"
        ),
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    await bot.send_log(member.guild, "user_logs", embed)

@bot.event
async def on_member_remove(member: discord.Member):
    now = datetime.datetime.now(datetime.timezone.utc)

    try:
        async for entry in member.guild.audit_logs(limit=1, action=discord.AuditLogAction.kick):
            if entry.target and entry.target.id == member.id:
                if (now - entry.created_at).total_seconds() < 5:
                    kick_embed = discord.Embed(
                        title="👢 Кик участника",
                        description=(
                            f"**Пользователь:** {member.mention} (`{member.name}` | `{member.id}`)\n"
                            f"**Модератор:** {entry.user.mention}\n"
                            f"**Причина:** {entry.reason or 'Не указана'}"
                        ),
                        color=discord.Color.dark_orange(),
                        timestamp=now
                    )
                    await bot.send_log(member.guild, "mod_logs", kick_embed)
    except discord.Forbidden:
        pass

    embed = discord.Embed(
        title="📤 Участник покинул сервер",
        description=f"**Пользователь:** {member.mention} (`{member.name}` | `{member.id}`)",
        color=discord.Color.red(),
        timestamp=now
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    await bot.send_log(member.guild, "user_logs", embed)

@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    now = datetime.datetime.now(datetime.timezone.utc)
    guild = after.guild

    if before.nick != after.nick:
        embed = discord.Embed(
            title="🏷️ Изменение никнейма",
            description=(
                f"**Пользователь:** {after.mention}\n"
                f"**Было:** `{before.nick or before.name}`\n"
                f"**Стало:** `{after.nick or after.name}`"
            ),
            color=discord.Color.blue(),
            timestamp=now
        )
        await bot.send_log(guild, "user_logs", embed)

    if before.roles != after.roles:
        added = [r.mention for r in after.roles if r not in before.roles]
        removed = [r.mention for r in before.roles if r not in after.roles]
        changes = []
        if added:
            changes.append(f"**Выданы роли:** {', '.join(added)}")
        if removed:
            changes.append(f"**Сняты роли:** {', '.join(removed)}")

        embed = discord.Embed(
            title="🛡️ Изменение ролей участника",
            description=f"**Пользователь:** {after.mention}\n" + "\n".join(changes),
            color=discord.Color.blurple(),
            timestamp=now
        )
        await bot.send_log(guild, "mod_logs", embed)

    if before.timed_out_until != after.timed_out_until:
        if after.timed_out_until:
            embed = discord.Embed(
                title="⏳ Выдан тайм-аут участнику",
                description=(
                    f"**Пользователь:** {after.mention}\n"
                    f"**Истекает:** {discord.utils.format_dt(after.timed_out_until, style='R')}"
                ),
                color=discord.Color.dark_orange(),
                timestamp=now
            )
        else:
            embed = discord.Embed(
                title="🔊 Тайм-аут снят",
                description=f"**Пользователь:** {after.mention}",
                color=discord.Color.green(),
                timestamp=now
            )
        await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    embed = discord.Embed(
        title="🔨 Блокировка участника (Бан)",
        description=f"**Пользователь:** {user.mention} (`{user.name}` | `{user.id}`)",
        color=discord.Color.dark_red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_member_unban(guild: discord.Guild, user: discord.User):
    embed = discord.Embed(
        title="🔓 Разблокировка участника (Разбан)",
        description=f"**Пользователь:** {user.mention} (`{user.name}` | `{user.id}`)",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_guild_role_update(before: discord.Role, after: discord.Role):
    if before.name != after.name or before.permissions != after.permissions:
        embed = discord.Embed(
            title="🛠️ Изменены настройки или права роли",
            description=f"**Роль:** {after.mention} (`{after.name}`)",
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        await bot.send_log(after.guild, "mod_logs", embed)

@bot.event
async def on_guild_channel_create(channel: discord.abc.GuildChannel):
    embed = discord.Embed(
        title="📁 Создан канал",
        description=f"**Канал:** {channel.mention} (`{channel.name}` | ID: `{channel.id}`)",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(channel.guild, "manager_logs", embed)

@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    embed = discord.Embed(
        title="🗑️ Удалён канал",
        description=f"**Название:** `{channel.name}` (ID: `{channel.id}`)",
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(channel.guild, "manager_logs", embed)

@bot.event
async def on_guild_channel_update(before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
    if before.name != after.name:
        embed = discord.Embed(
            title="⚙️ Изменён канал",
            description=f"**Канал:** {after.mention}\n**Старое имя:** `{before.name}`\n**Новое имя:** `{after.name}`",
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        await bot.send_log(after.guild, "manager_logs", embed)

@bot.event
async def on_guild_role_create(role: discord.Role):
    embed = discord.Embed(
        title="🆕 Создана роль",
        description=f"**Роль:** {role.mention} (`{role.name}` | ID: `{role.id}`)",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(role.guild, "manager_logs", embed)

@bot.event
async def on_guild_role_delete(role: discord.Role):
    embed = discord.Embed(
        title="🗑️ Удалена роль",
        description=f"**Роль:** `{role.name}` (ID: `{role.id}`)",
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(role.guild, "manager_logs", embed)

@bot.event
async def on_webhooks_update(channel: discord.abc.GuildChannel):
    embed = discord.Embed(
        title="🔗 Обновление вебхуков",
        description=f"Изменены вебхуки в канале {channel.mention} (`{channel.name}`)",
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(channel.guild, "manager_logs", embed)

@bot.event
async def on_invite_create(invite: discord.Invite):
    if not invite.guild:
        return
    embed = discord.Embed(
        title="📨 Создано приглашение",
        description=(
            f"**Код:** `{invite.code}`\n"
            f"**Создатель:** {invite.inviter.mention if invite.inviter else 'Неизвестно'}\n"
            f"**Канал:** {invite.channel.mention if invite.channel else 'Неизвестно'}"
        ),
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(invite.guild, "manager_logs", embed)

@bot.event
async def on_invite_delete(invite: discord.Invite):
    if not invite.guild:
        return
    embed = discord.Embed(
        title="🚫 Удалено приглашение",
        description=f"**Код:** `{invite.code}`",
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(invite.guild, "manager_logs", embed)

@bot.event
async def on_guild_emojis_update(guild: discord.Guild, before: list[discord.Emoji], after: list[discord.Emoji]):
    added = [str(e) for e in after if e not in before]
    removed = [e.name for e in before if e not in after]
    if not added and not removed:
        return

    parts = []
    if added:
        parts.append(f"**Добавлены:** {' '.join(added)}")
    if removed:
        parts.append(f"**Удалены:** {', '.join(f'`{n}`' for n in removed)}")

    embed = discord.Embed(
        title="😀 Обновление эмодзи сервера",
        description="\n".join(parts),
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(guild, "manager_logs", embed)

@bot.event
async def on_ready():
    print(f"Bot {bot.user} ({bot.user.id}) ready")

if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN not set")
    bot.run(TOKEN)
