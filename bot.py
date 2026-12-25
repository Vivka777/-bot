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
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

SUB_EXPIRED_MSG = "Срок подписки на сервисы [HAN] Бота истекли. Обратитесь к владельцу сервера."

SHOWCASE_LABELS = {
    "appeals": "Жалобы и апелляции",
    "apply": "Заявки в состав",
    "support": "Техподдержка",
    "call_admin": "Вызов администратора",
}

def is_guild_admin(interaction: discord.Interaction) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    return interaction.user.guild_permissions.administrator

def is_bot_owner(interaction: discord.Interaction) -> bool:
    return OWNER_ID != 0 and interaction.user.id == OWNER_ID

def parse_hex_color(hex_str: str) -> discord.Color:
    try:
        clean = hex_str.strip().lstrip("#")
        return discord.Color(int(clean, 16))
    except Exception:
        return discord.Color.red()

def update_embed_status(embed: discord.Embed, status_text: str, new_color: discord.Color) -> discord.Embed:
    new_embed = embed.copy()
    new_embed.color = new_color
    status_idx = None
    for idx, field in enumerate(new_embed.fields):
        if field.name == "Статус":
            status_idx = idx
            break
    if status_idx is not None:
        new_embed.set_field_at(status_idx, name="Статус", value=status_text, inline=False)
    else:
        new_embed.add_field(name="Статус", value=status_text, inline=False)
    return new_embed

def detect_showcase_type_from_embed(embed: discord.Embed) -> str:
    title = (embed.title or "").lower()
    if "жалоб" in title or "апелляц" in title:
        return "appeals"
    if "заявк" in title:
        return "apply"
    if "техподдержк" in title:
        return "support"
    if "вызов" in title:
        return "call_admin"
    return "appeals"

async def check_guild_subscription(bot_inst: "LogBot", guild: discord.Guild | None) -> bool:
    """Проверяет, есть ли у владельца сервера (или у овнера бота) активная подписка."""
    if not guild:
        return False
    if OWNER_ID != 0 and guild.owner_id == OWNER_ID:
        return True
    return await bot_inst.has_showcase_access(guild.owner_id)

async def can_handle_showcase(bot_inst: "LogBot", interaction: discord.Interaction, showcase_type: str) -> bool:
    """Проверяет права на нажатие кнопок: админ ИЛИ роль из handler_role_ids на сайте."""
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    perms = interaction.user.guild_permissions
    if perms.administrator or perms.manage_guild:
        return True
    showcases = await bot_inst.get_guild_showcases(interaction.guild.id)
    if showcases and showcase_type in showcases:
        allowed_role_ids = {str(r) for r in (showcases[showcase_type].get("handler_role_ids") or [])}
        if allowed_role_ids:
            user_role_ids = {str(r.id) for r in interaction.user.roles}
            if user_role_ids & allowed_role_ids:
                return True
    return False

class RequestActionView(discord.ui.View):
    """Кнопки под заявками, жалобами, апелляциями и техподдержкой."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="На рассмотрении",
        style=discord.ButtonStyle.secondary,
        emoji="⏳",
        custom_id="han_req:review",
    )
    async def btn_review(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return
        if not interaction.message or not interaction.message.embeds:
            return
        st = detect_showcase_type_from_embed(interaction.message.embeds[0])
        if not await can_handle_showcase(bot_inst, interaction, st):
            await interaction.response.send_message("⛔ У вас нет прав для обработки обращений.", ephemeral=True)
            return
        embed = update_embed_status(
            interaction.message.embeds[0],
            f"⏳ На рассмотрении • {interaction.user.mention}",
            discord.Color.gold()
        )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(
        label="Принять",
        style=discord.ButtonStyle.success,
        emoji="✅",
        custom_id="han_req:accept",
    )
    async def btn_accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return
        if not interaction.message or not interaction.message.embeds:
            return
        st = detect_showcase_type_from_embed(interaction.message.embeds[0])
        if not await can_handle_showcase(bot_inst, interaction, st):
            await interaction.response.send_message("⛔ У вас нет прав для обработки обращений.", ephemeral=True)
            return
        embed = update_embed_status(
            interaction.message.embeds[0],
            f"✅ Принято • {interaction.user.mention}",
            discord.Color.green()
        )
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(
        label="Отклонить",
        style=discord.ButtonStyle.danger,
        emoji="❌",
        custom_id="han_req:reject",
    )
    async def btn_reject(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return
        if not interaction.message or not interaction.message.embeds:
            return
        st = detect_showcase_type_from_embed(interaction.message.embeds[0])
        if not await can_handle_showcase(bot_inst, interaction, st):
            await interaction.response.send_message("⛔ У вас нет прав для обработки обращений.", ephemeral=True)
            return
        embed = update_embed_status(
            interaction.message.embeds[0],
            f"❌ Отклонено • {interaction.user.mention}",
            discord.Color.red()
        )
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)

class CallActionView(discord.ui.View):
    """Кнопка под вызовом сотрудника / администратора."""
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Принять вызов",
        style=discord.ButtonStyle.success,
        emoji="🚨",
        custom_id="han_call:accept",
    )
    async def btn_accept_call(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return
        if not await can_handle_showcase(bot_inst, interaction, "call_admin"):
            await interaction.response.send_message("⛔ У вас нет прав принимать вызовы.", ephemeral=True)
            return
        if not interaction.message or not interaction.message.embeds:
            return
        embed = update_embed_status(
            interaction.message.embeds[0],
            f"✅ Вызов принят • {interaction.user.mention}",
            discord.Color.green()
        )
        button.disabled = True
        button.label = "Вызов принят"
        await interaction.response.edit_message(embed=embed, view=self)

class ShowcaseModal(discord.ui.Modal):
    def __init__(self, showcase_type: str, showcase_cfg: dict, category_name: str, showcase_label: str):
        super().__init__(title=f"{showcase_label}: {category_name}"[:45])
        self.showcase_type = showcase_type
        self.showcase_cfg = showcase_cfg
        self.category_name = category_name
        self.showcase_label = showcase_label
        self.dynamic_inputs: list[tuple[str, discord.ui.TextInput]] = []

        fields = showcase_cfg.get("fields") or []
        if not fields:
            fields = [
                {"label": "Краткая тема", "placeholder": "Укажите суть обращения...", "style": "short", "required": True},
                {"label": "Подробное описание", "placeholder": "Опишите детали...", "style": "paragraph", "required": True},
            ]

        for f in fields[:5]:
            label = str(f.get("label", "Вопрос")).strip()[:45]
            if not label:
                continue
            placeholder = str(f.get("placeholder", "")).strip()[:100] or None
            style = discord.TextStyle.paragraph if f.get("style") == "paragraph" else discord.TextStyle.short
            required = bool(f.get("required", True))
            max_len = 1000 if style == discord.TextStyle.paragraph else 200

            ti = discord.ui.TextInput(
                label=label,
                placeholder=placeholder,
                style=style,
                required=required,
                max_length=max_len,
            )
            self.add_item(ti)
            self.dynamic_inputs.append((label, ti))

    async def on_submit(self, interaction: discord.Interaction):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return

        log_channel_id = self.showcase_cfg.get("log_channel_id")
        ping_role_id = self.showcase_cfg.get("ping_role_id")

        if not log_channel_id or not interaction.guild:
            await interaction.response.send_message(
                "⚠️ Канал для приёма обращений не настроен на сайте.",
                ephemeral=True
            )
            return

        channel = interaction.guild.get_channel(int(log_channel_id))
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "⚠️ Не удалось найти канал для приёма обращений.",
                ephemeral=True
            )
            return

        embed = discord.Embed(
            title=f"📨 Новое обращение: {self.showcase_label}",
            color=parse_hex_color(self.showcase_cfg.get("color", "#e61939")),
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.add_field(name="Отправитель", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=False)
        embed.add_field(name="Категория", value=self.category_name, inline=True)

        for label, ti in self.dynamic_inputs:
            val = ti.value.strip() if ti.value else "— не указано —"
            embed.add_field(name=label, value=val[:1024], inline=False)

        embed.add_field(name="Статус", value="🆕 Новое обращение (ожидает обработки)", inline=False)
        embed.set_footer(text=self.showcase_cfg.get("footer") or self.showcase_label)

        action_view = CallActionView() if self.showcase_type == "call_admin" else RequestActionView()
        content = f"<@&{ping_role_id}>" if ping_role_id else None
        try:
            await channel.send(content=content, embed=embed, view=action_view)
            await interaction.response.send_message(
                "✅ Ваше обращение успешно отправлено! Ожидайте ответа администрации.",
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "⛔ У бота нет прав писать в канал для приёма обращений.",
                ephemeral=True
            )

class ShowcaseSelect(discord.ui.Select):
    def __init__(self, showcase_type: str, showcase_cfg: dict, showcase_label: str):
        options_list = showcase_cfg.get("options") or ["Обращение"]
        select_options = [
            discord.SelectOption(label=opt[:100], value=opt[:100])
            for opt in options_list[:25]
        ]
        placeholder = (showcase_cfg.get("placeholder") or "Выберите категорию...")[:100]
        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=select_options,
            custom_id=f"han_showcase:{showcase_type}",
        )
        self.showcase_type = showcase_type
        self.showcase_cfg = showcase_cfg
        self.showcase_label = showcase_label

    async def callback(self, interaction: discord.Interaction):
        bot_inst: LogBot = interaction.client
        if not await check_guild_subscription(bot_inst, interaction.guild):
            await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
            return

        # Всегда подтягиваем свежий конфиг с сайта при открытии анкеты
        live_showcases = await bot_inst.get_guild_showcases(interaction.guild_id)
        cfg = (live_showcases or {}).get(self.showcase_type, self.showcase_cfg)
        if not cfg.get("enabled", True):
            await interaction.response.send_message(
                f"🔕 Витрина **{self.showcase_label}** отключена в настройках на сайте.",
                ephemeral=True
            )
            return

        chosen = self.values[0]
        modal = ShowcaseModal(self.showcase_type, cfg, chosen, self.showcase_label)
        await interaction.response.send_modal(modal)

class ShowcaseView(discord.ui.View):
    def __init__(self, showcase_type: str, showcase_cfg: dict, showcase_label: str):
        super().__init__(timeout=None)
        self.add_item(ShowcaseSelect(showcase_type, showcase_cfg, showcase_label))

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
        self.add_view(RequestActionView())
        self.add_view(CallActionView())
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

    async def has_showcase_access(self, user_id: int) -> bool:
        if user_id == OWNER_ID and OWNER_ID != 0:
            return True
        if not self.http_session or not SITE_API_URL or not BOT_API_SECRET:
            return False
        url = f"{SITE_API_URL}/api/bot/access"
        try:
            async with self.http_session.get(url, headers=self._headers(), timeout=5) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return str(user_id) in [str(u) for u in data.get("users", [])]
        except Exception as e:
            print(f"API access check error: {e}")
        return False

    async def get_guild_showcases(self, guild_id: int) -> dict | None:
        if not self.http_session or not SITE_API_URL or not BOT_API_SECRET:
            return None
        url = f"{SITE_API_URL}/api/bot/showcases/{guild_id}"
        try:
            async with self.http_session.get(url, headers=self._headers(), timeout=5) as resp:
                if resp.status == 200:
                    return await resp.json()
        except Exception as e:
            print(f"API showcases GET error: {e}")
        return None

    async def get_audit_actor(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        target_id: int | None = None,
        window_seconds: float = 10.0,
        extra_check=None,
    ) -> tuple[discord.abc.User | None, str | None]:
        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            async for entry in guild.audit_logs(limit=6, action=action):
                if (now - entry.created_at).total_seconds() > window_seconds:
                    continue
                if target_id is not None and entry.target is not None:
                    if getattr(entry.target, "id", None) != target_id:
                        continue
                if extra_check is not None and not extra_check(entry):
                    continue
                return entry.user, entry.reason
        except discord.Forbidden:
            return None, None
        except Exception:
            return None, None
        return None, None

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

@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, (app_commands.MissingPermissions, app_commands.CheckFailure)):
        msg = "⛔ У вас нет прав для использования этой команды."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
        return
    raise error

# ---------- КОМАНДЫ ВЛАДЕЛЬЦА (БЕЛЫЙ СПИСОК) ----------

@bot.tree.command(name="add_contact", description="[Owner] Выдать пользователю доступ к витринам")
@app_commands.describe(user_id="Discord ID пользователя")
async def add_contact(interaction: discord.Interaction, user_id: str):
    if not is_bot_owner(interaction):
        await interaction.response.send_message("⛔ Эта команда доступна только владельцу бота.", ephemeral=True)
        return
    uid = user_id.strip()
    if not uid.isdigit():
        await interaction.response.send_message("⚠️ Укажите корректный числовой Discord ID.", ephemeral=True)
        return

    url = f"{SITE_API_URL}/api/bot/access/add"
    try:
        async with bot.http_session.post(url, headers=bot._headers(), json={"user_id": uid}, timeout=5) as resp:
            if resp.status == 200:
                await interaction.response.send_message(
                    f"✅ Пользователь `{uid}` добавлен в белый список. Теперь он может настраивать витрины на сайте и запускать их команды.",
                    ephemeral=True
                )
            else:
                await interaction.response.send_message(f"⚠️ Ошибка API: статус {resp.status}", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"⚠️ Ошибка соединения с сайтом: `{e}`", ephemeral=True)

@bot.tree.command(name="remove_contact", description="[Owner] Забрать у пользователя доступ к витринам")
@app_commands.describe(user_id="Discord ID пользователя")
async def remove_contact(interaction: discord.Interaction, user_id: str):
    if not is_bot_owner(interaction):
        await interaction.response.send_message("⛔ Эта команда доступна только владельцу бота.", ephemeral=True)
        return
    uid = user_id.strip()
    url = f"{SITE_API_URL}/api/bot/access/remove"
    try:
        async with bot.http_session.post(url, headers=bot._headers(), json={"user_id": uid}, timeout=5) as resp:
            if resp.status == 200:
                await interaction.response.send_message(f"🗑️ Доступ для `{uid}` удалён.", ephemeral=True)
            else:
                await interaction.response.send_message(f"⚠️ Ошибка API: статус {resp.status}", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"⚠️ Ошибка соединения с сайтом: `{e}`", ephemeral=True)

@bot.tree.command(name="list_contacts", description="[Owner] Показать список пользователей с доступом к витринам")
async def list_contacts(interaction: discord.Interaction):
    if not is_bot_owner(interaction):
        await interaction.response.send_message("⛔ Эта команда доступна только владельцу бота.", ephemeral=True)
        return
    url = f"{SITE_API_URL}/api/bot/access"
    try:
        async with bot.http_session.get(url, headers=bot._headers(), timeout=5) as resp:
            if resp.status == 200:
                data = await resp.json()
                users = data.get("users", [])
                if not users:
                    await interaction.response.send_message("Список доступа пуст.", ephemeral=True)
                else:
                    lines = "\n".join(f"• `{u}` (<@{u}>)" for u in users)
                    await interaction.response.send_message(f"**Пользователи с доступом к витринам:**\n{lines}", ephemeral=True)
            else:
                await interaction.response.send_message(f"⚠️ Ошибка API: статус {resp.status}", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"⚠️ Ошибка соединения с сайтом: `{e}`", ephemeral=True)

# ---------- КОМАНДЫ ОТПРАВКИ ВИТРИН ----------

async def _send_showcase_command(interaction: discord.Interaction, showcase_type: str, label: str):
    if not await bot.has_showcase_access(interaction.user.id):
        await interaction.response.send_message(SUB_EXPIRED_MSG, ephemeral=True)
        return

    showcases = await bot.get_guild_showcases(interaction.guild_id)
    if not showcases or showcase_type not in showcases:
        await interaction.response.send_message(
            "⚠️ Не удалось загрузить настройки витрины с сайта.",
            ephemeral=True
        )
        return

    cfg = showcases[showcase_type]
    if not cfg.get("enabled", True):
        await interaction.response.send_message(
            f"🔕 Витрина **{label}** отключена в настройках на сайте.",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title=cfg.get("title") or label,
        description=cfg.get("description") or "",
        color=parse_hex_color(cfg.get("color", "#e61939")),
    )
    if cfg.get("footer"):
        embed.set_footer(text=cfg["footer"])

    view = ShowcaseView(showcase_type, cfg, label)
    await interaction.channel.send(embed=embed, view=view)
    await interaction.response.send_message(f"✅ Витрина **{label}** отправлена в этот канал.", ephemeral=True)

@bot.tree.command(name="setup_appeals", description="Отправить витрину жалоб и апелляций в текущий канал")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
async def setup_appeals(interaction: discord.Interaction):
    await _send_showcase_command(interaction, "appeals", "Жалобы и апелляции")

@bot.tree.command(name="setup_apply", description="Отправить витрину приёма заявок в состав в текущий канал")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
async def setup_apply(interaction: discord.Interaction):
    await _send_showcase_command(interaction, "apply", "Заявки в состав")

@bot.tree.command(name="setup_support", description="Отправить витрину техподдержки в текущий канал")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
async def setup_support(interaction: discord.Interaction):
    await _send_showcase_command(interaction, "support", "Техподдержка")

@bot.tree.command(name="setup_call", description="Отправить витрину вызова сотрудника / администратора в текущий канал")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
async def setup_call(interaction: discord.Interaction):
    await _send_showcase_command(interaction, "call_admin", "Вызов администратора")

# ---------- КОМАНДЫ ЛОГИРОВАНИЯ (ВСЕГДА БЕСПЛАТНО) ----------

@bot.tree.command(name="set_log", description="Быстро привязать канал для категории логов")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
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
    if not is_guild_admin(interaction):
        await interaction.response.send_message(
            "⛔ Эта команда доступна только администраторам этого сервера.",
            ephemeral=True
        )
        return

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
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.check(is_guild_admin)
async def reload_config(interaction: discord.Interaction):
    if not is_guild_admin(interaction):
        await interaction.response.send_message(
            "⛔ Эта команда доступна только администраторам этого сервера.",
            ephemeral=True
        )
        return

    bot.config_cache.pop(interaction.guild_id, None)
    await bot.get_guild_config(interaction.guild_id)
    await interaction.response.send_message("🔄 Настройки сервера обновлены.", ephemeral=True)

# ---------- СОБЫТИЯ ЛОГИРОВАНИЯ ----------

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
        actor, _ = await bot.get_audit_actor(
            member.guild,
            discord.AuditLogAction.member_disconnect,
            target_id=None,
            window_seconds=6.0
        )
        actor_line = f"\n**Отключил:** {actor.mention} (`{actor.id}`)" if actor else ""
        embed = discord.Embed(
            title="🔇 Выход из голосового канала",
            description=f"Пользователь {member.mention} вышел из {before.channel.mention}{actor_line}",
            color=discord.Color.red(),
            timestamp=now
        )
        await bot.send_log(member.guild, "voice_logs", embed)

    elif before.channel != after.channel:
        actor, _ = await bot.get_audit_actor(
            member.guild,
            discord.AuditLogAction.member_move,
            target_id=None,
            window_seconds=6.0
        )
        actor_line = f"\n**Переместил:** {actor.mention} (`{actor.id}`)" if actor else ""
        embed = discord.Embed(
            title="🔀 Перемещение между каналами",
            description=(
                f"Пользователь {member.mention}\n"
                f"**Из:** {before.channel.mention}\n"
                f"**В:** {after.channel.mention}{actor_line}"
            ),
            color=discord.Color.blue(),
            timestamp=now
        )
        await bot.send_log(member.guild, "voice_logs", embed)

@bot.event
async def on_message_delete(message: discord.Message):
    if not message.guild or (message.author and message.author.bot):
        return

    actor_text = "Сам автор (или нет прав на журнал аудита)"
    if message.author:
        actor, _ = await bot.get_audit_actor(
            message.guild,
            discord.AuditLogAction.message_delete,
            target_id=message.author.id,
            window_seconds=10.0,
            extra_check=lambda e: getattr(e.extra, "channel", None) is None or e.extra.channel.id == message.channel.id
        )
        if actor:
            actor_text = f"{actor.mention} (`{actor.id}`)"

    content = message.content or "*[Пусто / вложение]*"
    author_text = f"{message.author.mention} (`{message.author.id}`)" if message.author else "Неизвестно"
    embed = discord.Embed(
        title="🗑️ Удаление сообщения",
        description=(
            f"**Автор:** {author_text}\n"
            f"**Кто удалил:** {actor_text}\n"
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
            f"**Автор:** {before.author.mention} (`{before.author.id}`)\n"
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

    actor, reason = await bot.get_audit_actor(
        member.guild,
        discord.AuditLogAction.kick,
        target_id=member.id,
        window_seconds=8.0
    )
    if actor:
        kick_embed = discord.Embed(
            title="👢 Кик участника",
            description=(
                f"**Пользователь:** {member.mention} (`{member.name}` | `{member.id}`)\n"
                f"**Кто кикнул:** {actor.mention} (`{actor.id}`)\n"
                f"**Причина:** {reason or 'Не указана'}"
            ),
            color=discord.Color.dark_orange(),
            timestamp=now
        )
        await bot.send_log(member.guild, "mod_logs", kick_embed)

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
        actor, _ = await bot.get_audit_actor(
            guild,
            discord.AuditLogAction.member_update,
            target_id=after.id,
            window_seconds=8.0
        )
        actor_line = f"\n**Кто изменил:** {actor.mention} (`{actor.id}`)" if actor else ""
        embed = discord.Embed(
            title="🏷️ Изменение никнейма",
            description=(
                f"**Пользователь:** {after.mention} (`{after.id}`)\n"
                f"**Было:** `{before.nick or before.name}`\n"
                f"**Стало:** `{after.nick or after.name}`{actor_line}"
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

        actor, _ = await bot.get_audit_actor(
            guild,
            discord.AuditLogAction.member_role_update,
            target_id=after.id,
            window_seconds=8.0
        )
        actor_line = f"\n**Кто изменил:** {actor.mention} (`{actor.id}`)" if actor else ""

        embed = discord.Embed(
            title="🛡️ Изменение ролей участника",
            description=f"**Пользователь:** {after.mention} (`{after.id}`)\n" + "\n".join(changes) + actor_line,
            color=discord.Color.blurple(),
            timestamp=now
        )
        await bot.send_log(guild, "mod_logs", embed)

    if before.timed_out_until != after.timed_out_until:
        actor, reason = await bot.get_audit_actor(
            guild,
            discord.AuditLogAction.member_update,
            target_id=after.id,
            window_seconds=8.0
        )
        actor_line = f"\n**Кто выдал/снял:** {actor.mention} (`{actor.id}`)" if actor else ""
        reason_line = f"\n**Причина:** {reason}" if reason else ""

        if after.timed_out_until:
            embed = discord.Embed(
                title="⏳ Выдан тайм-аут участнику",
                description=(
                    f"**Пользователь:** {after.mention} (`{after.id}`)\n"
                    f"**Истекает:** {discord.utils.format_dt(after.timed_out_until, style='R')}{actor_line}{reason_line}"
                ),
                color=discord.Color.dark_orange(),
                timestamp=now
            )
        else:
            embed = discord.Embed(
                title="🔊 Тайм-аут снят",
                description=f"**Пользователь:** {after.mention} (`{after.id}`){actor_line}",
                color=discord.Color.green(),
                timestamp=now
            )
        await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_member_ban(guild: discord.Guild, user: discord.User):
    actor, reason = await bot.get_audit_actor(
        guild,
        discord.AuditLogAction.ban,
        target_id=user.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто забанил:** {actor.mention} (`{actor.id}`)" if actor else ""
    reason_line = f"\n**Причина:** {reason}" if reason else ""
    embed = discord.Embed(
        title="🔨 Блокировка участника (Бан)",
        description=f"**Пользователь:** {user.mention} (`{user.name}` | `{user.id}`){actor_line}{reason_line}",
        color=discord.Color.dark_red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_member_unban(guild: discord.Guild, user: discord.User):
    actor, reason = await bot.get_audit_actor(
        guild,
        discord.AuditLogAction.unban,
        target_id=user.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто разбанил:** {actor.mention} (`{actor.id}`)" if actor else ""
    reason_line = f"\n**Причина:** {reason}" if reason else ""
    embed = discord.Embed(
        title="🔓 Разблокировка участника (Разбан)",
        description=f"**Пользователь:** {user.mention} (`{user.name}` | `{user.id}`){actor_line}{reason_line}",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(guild, "mod_logs", embed)

@bot.event
async def on_guild_role_update(before: discord.Role, after: discord.Role):
    if before.name != after.name or before.permissions != after.permissions:
        actor, _ = await bot.get_audit_actor(
            after.guild,
            discord.AuditLogAction.role_update,
            target_id=after.id,
            window_seconds=10.0
        )
        actor_line = f"\n**Кто изменил:** {actor.mention} (`{actor.id}`)" if actor else ""
        embed = discord.Embed(
            title="🛠️ Изменены настройки или права роли",
            description=f"**Роль:** {after.mention} (`{after.name}`){actor_line}",
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        await bot.send_log(after.guild, "mod_logs", embed)

@bot.event
async def on_guild_channel_create(channel: discord.abc.GuildChannel):
    actor, _ = await bot.get_audit_actor(
        channel.guild,
        discord.AuditLogAction.channel_create,
        target_id=channel.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто создал:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="📁 Создан канал",
        description=f"**Канал:** {channel.mention} (`{channel.name}` | ID: `{channel.id}`){actor_line}",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(channel.guild, "manager_logs", embed)

@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    actor, _ = await bot.get_audit_actor(
        channel.guild,
        discord.AuditLogAction.channel_delete,
        target_id=channel.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто удалил:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="🗑️ Удалён канал",
        description=f"**Название:** `{channel.name}` (ID: `{channel.id}`){actor_line}",
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(channel.guild, "manager_logs", embed)

@bot.event
async def on_guild_channel_update(before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
    if before.name != after.name:
        actor, _ = await bot.get_audit_actor(
            after.guild,
            discord.AuditLogAction.channel_update,
            target_id=after.id,
            window_seconds=10.0
        )
        actor_line = f"\n**Кто изменил:** {actor.mention} (`{actor.id}`)" if actor else ""
        embed = discord.Embed(
            title="⚙️ Изменён канал",
            description=f"**Канал:** {after.mention}\n**Старое имя:** `{before.name}`\n**Новое имя:** `{after.name}`{actor_line}",
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(datetime.timezone.utc)
        )
        await bot.send_log(after.guild, "manager_logs", embed)

@bot.event
async def on_guild_role_create(role: discord.Role):
    actor, _ = await bot.get_audit_actor(
        role.guild,
        discord.AuditLogAction.role_create,
        target_id=role.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто создал:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="🆕 Создана роль",
        description=f"**Роль:** {role.mention} (`{role.name}` | ID: `{role.id}`){actor_line}",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(role.guild, "manager_logs", embed)

@bot.event
async def on_guild_role_delete(role: discord.Role):
    actor, _ = await bot.get_audit_actor(
        role.guild,
        discord.AuditLogAction.role_delete,
        target_id=role.id,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто удалил:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="🗑️ Удалена роль",
        description=f"**Роль:** `{role.name}` (ID: `{role.id}`){actor_line}",
        color=discord.Color.red(),
        timestamp=datetime.datetime.now(datetime.timezone.utc)
    )
    await bot.send_log(role.guild, "manager_logs", embed)

@bot.event
async def on_webhooks_update(channel: discord.abc.GuildChannel):
    actor = None
    for act in (
        discord.AuditLogAction.webhook_create,
        discord.AuditLogAction.webhook_delete,
        discord.AuditLogAction.webhook_update,
    ):
        found, _ = await bot.get_audit_actor(channel.guild, act, target_id=None, window_seconds=10.0)
        if found:
            actor = found
            break
    actor_line = f"\n**Кто изменил:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="🔗 Обновление вебхуков",
        description=f"Изменены вебхуки в канале {channel.mention} (`{channel.name}`){actor_line}",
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
    actor, _ = await bot.get_audit_actor(
        invite.guild,
        discord.AuditLogAction.invite_delete,
        target_id=None,
        window_seconds=10.0
    )
    actor_line = f"\n**Кто удалил:** {actor.mention} (`{actor.id}`)" if actor else ""
    embed = discord.Embed(
        title="🚫 Удалено приглашение",
        description=f"**Код:** `{invite.code}`{actor_line}",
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

    actor = None
    for act in (
        discord.AuditLogAction.emoji_create,
        discord.AuditLogAction.emoji_delete,
        discord.AuditLogAction.emoji_update,
    ):
        found, _ = await bot.get_audit_actor(guild, act, target_id=None, window_seconds=10.0)
        if found:
            actor = found
            break

    parts = []
    if added:
        parts.append(f"**Добавлены:** {' '.join(added)}")
    if removed:
        parts.append(f"**Удалены:** {', '.join(f'`{n}`' for n in removed)}")
    if actor:
        parts.append(f"**Кто изменил:** {actor.mention} (`{actor.id}`)")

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
