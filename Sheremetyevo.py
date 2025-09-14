import discord
from discord.ext import commands, tasks
from discord import app_commands
import asyncio
import json
import re
import os
import subprocess
import datetime
from zoneinfo import ZoneInfo  # Python 3.9+ без pytz

# Настройки бота
TOKEN = ''  # Замените на токен вашего бота
VOICE_CHANNEL_ID = 1289694911234310155
TEXT_CHANNEL_ID = 1416788204702662707

WELCOME_SOUND = "sounds/welcome.mp3"
TRAVEL_SOUND = "sounds/travel.mp3"
STARTUP_SOUND = "sounds/welcome.mp3"

if not os.path.exists('sounds'):
    os.makedirs('sounds')

# База серверов
try:
    with open('servers.json', 'r') as f:
        servers = json.load(f)
except FileNotFoundError:
    servers = {}

def save_servers():
    with open('servers.json', 'w') as f:
        json.dump(servers, f, indent=4, ensure_ascii=False)

def check_ffmpeg():
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix='/', intents=intents)

# ---- Вспомогательные функции ----
def play_audio(voice_client: discord.VoiceClient, file_path: str):
    try:
        if voice_client.is_playing():
            voice_client.stop()
    except Exception:
        pass
    if os.path.exists(file_path):
        source = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(file_path))
        voice_client.play(source, after=lambda e: print(f'Ошибка воспроизведения: {e}') if e else None)

async def ensure_connect_and_play(play_sound: bool = False):
    channel = bot.get_channel(VOICE_CHANNEL_ID)
    if not channel or not isinstance(channel, discord.VoiceChannel):
        print("Целевой голосовой канал не найден.")
        return
    try:
        voice_client = discord.utils.get(bot.voice_clients, guild=channel.guild)
        if not voice_client or not voice_client.is_connected():
            voice_client = await channel.connect()
            print("Подключился к голосовому каналу.")
            if play_sound:
                play_audio(voice_client, STARTUP_SOUND)
        elif voice_client.channel.id != VOICE_CHANNEL_ID:
            await voice_client.move_to(channel)
            print("Переместился в целевой канал.")
            if play_sound:
                play_audio(voice_client, STARTUP_SOUND)
        else:
            if play_sound:
                play_audio(voice_client, STARTUP_SOUND)
    except Exception as e:
        print(f"Ошибка при подключении к войсу: {e}")

async def background_supervisor():
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            await ensure_connect_and_play(play_sound=False)
        except Exception as e:
            print("Supervisor error:", e)
        await asyncio.sleep(20)

# ---- Проверка списка серверов ----
async def check_servers_validity():
    """Проверяет все сохранённые сервера: название и валидность ссылки."""
    channel = bot.get_channel(TEXT_CHANNEL_ID)
    changed = []
    removed = []
    for guild_id, server_info in list(servers.items()):
        code = server_info['invite_code']
        try:
            invite = await bot.fetch_invite(code, with_expiration=True)
        except Exception:
            removed.append(server_info['name'])
            servers.pop(guild_id)
            continue

        if invite.expires_at is not None or invite.revoked:
            removed.append(server_info['name'])
            servers.pop(guild_id)
            continue

        if invite.guild.name != server_info['name']:
            servers[guild_id]['name'] = invite.guild.name
            changed.append((server_info['name'], invite.guild.name))

    save_servers()
    if channel:
        if removed:
            await channel.send(
                "⚠️ Ссылки больше невалидны и удалены: " + ", ".join(removed)
            )
        if changed:
            lines = [f"«{old}» ➡️ «{new}»" for old, new in changed]
            await channel.send(
                "ℹ️ Названия серверов обновлены:\n" + "\n".join(lines)
            )

@tasks.loop(minutes=1)
async def daily_check():
    tz = ZoneInfo("Europe/Moscow")
    now = datetime.datetime.now(tz)
    if now.hour == 0 and now.minute == 0:
        await check_servers_validity()

# ---- События ----
@bot.event
async def on_ready():
    print(f'Бот {bot.user} запущен!')
    try:
        synced = await bot.tree.sync()
        print(f"Синхронизировано {len(synced)} команд")
    except Exception as e:
        print(f"Ошибка синхронизации команд: {e}")
    asyncio.create_task(ensure_connect_and_play(play_sound=True))
    bot.loop.create_task(background_supervisor())
    asyncio.create_task(check_servers_validity())
    daily_check.start()

@bot.event
async def on_voice_state_update(member, before, after):
    if member.id == bot.user.id:
        if before.channel and (not after.channel or (after.channel and after.channel.id != VOICE_CHANNEL_ID)):
            print("Бота переместили или отключили — переподключаемся и проигрываем мелодию.")
            asyncio.create_task(ensure_connect_and_play(play_sound=True))

@bot.event
async def on_member_join(member):
    channel = bot.get_channel(VOICE_CHANNEL_ID)
    if not channel or not isinstance(channel, discord.VoiceChannel):
        return
    voice_client = discord.utils.get(bot.voice_clients, guild=channel.guild)
    if not voice_client or not voice_client.is_connected():
        await ensure_connect_and_play(play_sound=False)
        voice_client = discord.utils.get(bot.voice_clients, guild=channel.guild)
    if voice_client and voice_client.is_connected() and os.path.exists(WELCOME_SOUND):
        play_audio(voice_client, WELCOME_SOUND)
        print(f"Проиграна приветственная мелодия для {member.name}")

# ---- Команды ----
@bot.tree.command(name="add", description="Добавить новый сервер для путешествий")
async def add(interaction: discord.Interaction):
    allowed_channel = bot.get_channel(TEXT_CHANNEL_ID)
    if interaction.channel_id != TEXT_CHANNEL_ID:
        await interaction.response.send_message(
            f"Эта команда доступна только в канале **#{allowed_channel.name}**!",
            ephemeral=True
        )
        return

    class AddModal(discord.ui.Modal, title="Добавить сервер"):
        invite_link = discord.ui.TextInput(
            label="Пригласительная ссылка или код",
            placeholder="https://discord.gg/example или example",
            required=True
        )

        async def on_submit(self, interaction: discord.Interaction):
            raw = self.invite_link.value.strip()
            if "discord.gg" in raw or "discordapp.com/invite" in raw:
                code = raw.split('/')[-1].split('?')[0]
            else:
                code = raw
            try:
                invite = await bot.fetch_invite(code, with_expiration=True)
            except Exception:
                await interaction.response.send_message("Неверная ссылка приглашения или код!", ephemeral=True)
                return
            if not invite or not getattr(invite, "guild", None):
                await interaction.response.send_message("Приглашение не ведёт на сервер или недействительно!", ephemeral=True)
                return
            if invite.expires_at is not None:
                await interaction.response.send_message("Приглашение должно быть **бессрочным**!", ephemeral=True)
                return
            if getattr(invite, "max_uses", None) not in (0, None):
                await interaction.response.send_message("Приглашение должно иметь **неограниченное количество использований**!", ephemeral=True)
                return
            if getattr(invite, "temporary", False):
                await interaction.response.send_message("Приглашение не должно быть временным!", ephemeral=True)
                return
            if getattr(invite, "revoked", False):
                await interaction.response.send_message("Приглашение уже отозвано!", ephemeral=True)
                return
            if bot.get_guild(invite.guild.id) is not None:
                await interaction.response.send_message("Бот уже состоит на этом сервере!", ephemeral=True)
                return
            guild_id_str = str(invite.guild.id)
            if guild_id_str in servers:
                await interaction.response.send_message("Этот сервер уже добавлен!", ephemeral=True)
                return
            servers[guild_id_str] = {
                'name': invite.guild.name,
                'invite_code': invite.code,
                'invite_url': f"https://discord.gg/{invite.code}"
            }
            save_servers()
            await interaction.response.send_message(
                f"Сервер **{invite.guild.name}** успешно добавлен!",
                ephemeral=True
            )

    await interaction.response.send_modal(AddModal())

@bot.tree.command(name="travel", description="Отправиться в путешествие на другой сервер")
async def travel(interaction: discord.Interaction):
    if interaction.channel_id != TEXT_CHANNEL_ID:
        await interaction.response.send_message("Эта команда доступна только в определенном канале!", ephemeral=True)
        return
    if not servers:
        await interaction.response.send_message("Пока нет доступных серверов для путешествий!", ephemeral=True)
        return

    class ServerSelect(discord.ui.Select):
        def __init__(self):
            options = []
            for server_id, server_info in servers.items():
                options.append(discord.SelectOption(
                    label=server_info['name'],
                    value=server_id,
                    description=f"Путешествие на {server_info['name']}"
                ))
            super().__init__(placeholder="Выберите сервер для путешествия", options=options, max_values=1)

        async def callback(self, interaction: discord.Interaction):
            selected_server = servers[self.values[0]]
            embed = discord.Embed(
                title="✈️ Авиабилет Шереметьево",
                description=f"Рейс до **{selected_server['name']}**",
                color=0xffa500
            )
            embed.add_field(name="Ссылка для присоединения", value=selected_server['invite_url'], inline=False)
            embed.set_footer(text="Приятного полёта!")
            try:
                await interaction.user.send(embed=embed)
                await interaction.response.send_message("✈️ Авиабилет отправлен в личные сообщения!", ephemeral=True)
            except discord.Forbidden:
                await interaction.response.send_message("Не удалось отправить авиабилет в личные сообщения — откройте ЛС!", ephemeral=True)
            voice_channel = bot.get_channel(VOICE_CHANNEL_ID)
            if voice_channel and isinstance(voice_channel, discord.VoiceChannel):
                voice_client = discord.utils.get(bot.voice_clients, guild=voice_channel.guild)
                if not voice_client or not voice_client.is_connected():
                    await ensure_connect_and_play(play_sound=False)
                    voice_client = discord.utils.get(bot.voice_clients, guild=voice_channel.guild)
                if voice_client and voice_client.is_connected() and os.path.exists(TRAVEL_SOUND):
                    play_audio(voice_client, TRAVEL_SOUND)
                    print("Воспроизведена мелодия вылета")

    class ServerView(discord.ui.View):
        def __init__(self):
            super().__init__()
            self.add_item(ServerSelect())

    await interaction.response.send_message("Выберите сервер для путешествия:", view=ServerView(), ephemeral=True)

# ---- Запуск ----
if __name__ == "__main__":
    if not check_ffmpeg():
        print("Ошибка: FFmpeg не найден. Установите FFmpeg и добавьте его в PATH.")
    else:
        if not TOKEN:
            print("ERROR: DISCORD_TOKEN не задан в окружении.")
        else:
            bot.run(TOKEN)