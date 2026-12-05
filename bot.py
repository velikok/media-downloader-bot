import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
import telebot
from telebot import types

import config
import downloader

if not config.BOT_TOKEN or "your_telegram_bot_token" in config.BOT_TOKEN:
    raise RuntimeError(
        "Не задан BOT_TOKEN! Скопируйте .env.example в .env и вставьте токен от @BotFather "
        "или задайте переменную окружения BOT_TOKEN."
    )

bot = telebot.TeleBot(config.BOT_TOKEN, parse_mode="HTML")
executor = ThreadPoolExecutor(max_workers=2)

URL_REGEX = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

# Состояния пользователей
user_modes = {}  # user_id -> "ask" | "auto_video" | "auto_audio"
pending_urls = {}  # token -> {"url": str, "title": str, "thumbnail": str, "user_id": int, "ts": float}
stats = {"videos": 0, "audios": 0, "pc_saves": 0}


def is_authorized(user_id: int) -> bool:
    """Проверяет доступ пользователя к боту."""
    if config.ALLOW_ALL:
        return True
    return user_id in config.ALLOWED_USER_IDS


def get_mode(user_id: int) -> str:
    return user_modes.get(user_id, "ask")


def get_main_keyboard(user_id: int) -> types.ReplyKeyboardMarkup:
    mode = get_mode(user_id)
    mode_labels = {
        "ask": "🎛 Режим: Спрашивать",
        "auto_video": "⚡ Режим: Авто-Видео",
        "auto_audio": "🎧 Режим: Авто-MP3",
    }
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton(mode_labels[mode]),
        types.KeyboardButton("📁 Папка загрузок"),
    )
    markup.add(
        types.KeyboardButton("📊 Статистика"),
        types.KeyboardButton("🌐 Поддерживаемые сайты"),
    )
    return markup


def _cleanup_old_tokens() -> None:
    now = time.time()
    expired = [k for k, v in pending_urls.items() if now - v["ts"] > 3600]
    for k in expired:
        pending_urls.pop(k, None)


def _build_choice_keyboard(token: str, has_thumb: bool) -> types.InlineKeyboardMarkup:
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton("🎬 Видео в Telegram (до 48 МБ)", callback_data=f"dl:vid_tg:{token}"),
        types.InlineKeyboardButton("🔥 Макс. качество (на сервер/ПК)", callback_data=f"dl:vid_pc:{token}"),
        types.InlineKeyboardButton("🎵 Только аудио (MP3)", callback_data=f"dl:audio:{token}"),
    )
    if has_thumb:
        markup.add(types.InlineKeyboardButton("🖼 Скачать обложку", callback_data=f"dl:thumb:{token}"))
    return markup


def _process_download_job(chat_id: int, status_msg_id: int, url: str, mode: str, info_thumb: str = "") -> None:
    """Фоновая задача скачивания и отправки медиа."""
    job_id = uuid.uuid4().hex[:10]

    def update_status(text: str) -> None:
        try:
            bot.edit_message_text(text, chat_id, status_msg_id)
        except Exception:
            pass

    try:
        if mode == "thumb":
            if not info_thumb:
                update_status("❌ У этого ролика нет доступной обложки.")
                return
            bot.send_chat_action(chat_id, "upload_photo")
            bot.send_photo(chat_id, info_thumb, caption="🖼 Обложка видео")
            try:
                bot.delete_message(chat_id, status_msg_id)
            except Exception:
                pass
            return

        label = {
            "vid_tg": "видео для Telegram",
            "vid_pc": "видео в максимальном качестве на диск",
            "audio": "аудио (MP3)",
        }.get(mode, "файл")

        update_status(f"⏳ <b>Скачиваю {label}...</b>")
        result = downloader.download_media(url, mode, job_id)
        file_path = result["file_path"]
        title = result["title"]
        size_mb = result["size_mb"]

        if mode == "vid_pc":
            stats["pc_saves"] += 1
            update_status(
                f"✅ <b>Сохранено на диск!</b>\n\n"
                f"🎬 <b>{title}</b>\n"
                f"📦 Размер: <b>{size_mb:.1f} МБ</b>\n"
                f"📁 Путь: <code>{file_path}</code>"
            )
            return

        if result.get("too_large_for_tg"):
            stats["pc_saves"] += 1
            update_status(
                f"⚠️ <b>Файл оказался больше 50 МБ ({size_mb:.1f} МБ)</b> и даже после сжатия превышает лимит Telegram.\n\n"
                f"🔥 Оригинал сохранен локально:\n<code>{file_path}</code>"
            )
            return

        note = " (сжато под лимит ТГ, оригинал сохранен локально)" if result.get("compressed") else ""
        update_status(f"📤 <b>Отправляю в Telegram ({size_mb:.1f} МБ)...</b>")

        if mode == "audio":
            bot.send_chat_action(chat_id, "upload_audio")
            with open(file_path, "rb") as f:
                bot.send_audio(
                    chat_id,
                    f,
                    title=title[:60],
                    performer=(result.get("uploader") or "")[:40],
                    duration=result.get("duration") or None,
                    caption=f"🎵 <b>{title}</b>",
                )
            stats["audios"] += 1
        else:
            bot.send_chat_action(chat_id, "upload_video")
            w, h, dur = downloader.get_video_dimensions_and_duration(file_path)
            with open(file_path, "rb") as f:
                bot.send_video(
                    chat_id,
                    f,
                    duration=dur or result.get("duration") or None,
                    width=w or None,
                    height=h or None,
                    supports_streaming=True,
                    caption=f"🎬 <b>{title}</b>{note}",
                )
            stats["videos"] += 1

        try:
            bot.delete_message(chat_id, status_msg_id)
        except Exception:
            pass

    except Exception as e:
        err_text = str(e)
        if len(err_text) > 300:
            err_text = err_text[:300] + "..."
        update_status(
            f"❌ <b>Не удалось скачать по этой ссылке.</b>\n\n"
            f"<i>Причина:</i> <code>{err_text}</code>\n\n"
            f"💡 Подсказка: если сервис ограничивает доступ с вашего IP, проверьте прокси <code>YTDLP_PROXY</code> или локацию сервера."
        )
    finally:
        if mode != "vid_pc":
            downloader.cleanup_temp_files(job_id)


# --- ОБРАБОТЧИКИ КОМАНД И МЕНЮ ---

@bot.message_handler(commands=["start", "help"])
def handle_start(message):
    if not is_authorized(message.from_user.id):
        bot.send_message(message.chat.id, "⛔ Доступ запрещен. Это приватный бот.")
        return

    name = message.from_user.first_name or "друг"
    text = (
        f"👋 <b>Привет, {name}!</b>\n\n"
        f"Это бот-скачиватель медиа.\n"
        f"Просто пришли ссылку на видео или трек (TikTok, Reels, YouTube, Shorts, VK, SoundCloud и др.).\n\n"
        f"🎛 <b>Текущий режим</b> переключается кнопкой снизу:\n"
        f"• <b>Спрашивать</b> — выбор формата (в ТГ, на сервер/ПК в макс. качестве или MP3)\n"
        f"• <b>Авто-Видео</b> — сразу качает и кидает видео в чат\n"
        f"• <b>Авто-MP3</b> — сразу вытаскивает аудиодорожку в MP3"
    )
    bot.send_message(message.chat.id, text, reply_markup=get_main_keyboard(message.from_user.id))


@bot.message_handler(func=lambda m: is_authorized(m.from_user.id) and (m.text or "").startswith(("🎛 Режим:", "⚡ Режим:", "🎧 Режим:")))
def handle_switch_mode(message):
    uid = message.from_user.id
    order = ["ask", "auto_video", "auto_audio"]
    curr = get_mode(uid)
    next_mode = order[(order.index(curr) + 1) % len(order)]
    user_modes[uid] = next_mode

    desc = {
        "ask": "🎛 Включен режим <b>«Спрашивать формат»</b> при каждой ссылке.",
        "auto_video": "⚡ Включен режим <b>«Авто-Видео»</b> — бот будет сразу скачивать видео в Telegram.",
        "auto_audio": "🎧 Включен режим <b>«Авто-MP3»</b> — бот будет сразу вытаскивать MP3 из любой ссылки.",
    }
    bot.send_message(message.chat.id, desc[next_mode], reply_markup=get_main_keyboard(uid))


@bot.message_handler(func=lambda m: is_authorized(m.from_user.id) and m.text in ("📁 Папка загрузок", "📁 Папка на ПК"))
def handle_pc_folder(message):
    files = []
    if os.path.exists(config.PC_DOWNLOADS_DIR):
        files = sorted(os.listdir(config.PC_DOWNLOADS_DIR), reverse=True)[:8]
    files_list = "\n".join(f"• <code>{f}</code>" for f in files) if files else "<i>Пока пусто</i>"
    bot.send_message(
        message.chat.id,
        f"📁 <b>Папка для крупных файлов на сервере/ПК:</b>\n"
        f"<code>{config.PC_DOWNLOADS_DIR}</code>\n\n"
        f"<b>Последние файлы:</b>\n{files_list}",
    )


@bot.message_handler(func=lambda m: is_authorized(m.from_user.id) and m.text == "📊 Статистика")
def handle_stats(message):
    bot.send_message(
        message.chat.id,
        f"📊 <b>Статистика за текущую сессию:</b>\n\n"
        f"🎬 Отправлено видео в ТГ: <b>{stats['videos']}</b>\n"
        f"🎵 Отправлено MP3: <b>{stats['audios']}</b>\n"
        f"💾 Сохранено на диск: <b>{stats['pc_saves']}</b>",
    )


@bot.message_handler(func=lambda m: is_authorized(m.from_user.id) and m.text == "🌐 Поддерживаемые сайты")
def handle_sites(message):
    bot.send_message(
        message.chat.id,
        "🌐 <b>Что умеет скачивать бот (на базе yt-dlp + ffmpeg):</b>\n\n"
        "• <b>YouTube и YouTube Shorts</b> (видео / 4K на диск / MP3)\n"
        "• <b>TikTok</b> (без водяного знака)\n"
        "• <b>Instagram Reels / Посты</b>\n"
        "• <b>VK Видео и VK Клипы</b>\n"
        "• <b>Twitch клипы, X (Twitter), Reddit, Pinterest</b>\n"
        "• <b>SoundCloud, Bandcamp</b> и сотни других сайтов",
    )


# --- ОБРАБОТКА ССЫЛОК ---

@bot.message_handler(func=lambda m: is_authorized(m.from_user.id) and bool(URL_REGEX.search(m.text or "")))
def handle_url_message(message):
    url = URL_REGEX.search(message.text).group(0)
    uid = message.from_user.id
    mode = get_mode(uid)

    if mode == "auto_video":
        status_msg = bot.send_message(message.chat.id, "⏳ <b>Авто-режим:</b> запускаю загрузку видео...")
        executor.submit(_process_download_job, message.chat.id, status_msg.message_id, url, "vid_tg")
        return

    if mode == "auto_audio":
        status_msg = bot.send_message(message.chat.id, "⏳ <b>Авто-режим:</b> извлекаю аудио MP3...")
        executor.submit(_process_download_job, message.chat.id, status_msg.message_id, url, "audio")
        return

    status_msg = bot.send_message(message.chat.id, "🔎 <b>Анализирую ссылку...</b>")

    def prepare_options():
        try:
            _cleanup_old_tokens()
            info = downloader.fetch_media_info(url)
            token = uuid.uuid4().hex[:8]
            pending_urls[token] = {
                "url": url,
                "title": info["title"],
                "thumbnail": info["thumbnail"],
                "user_id": uid,
                "ts": time.time(),
            }
            text = (
                f"🎬 <b>{info['title']}</b>\n\n"
                f"• Площадка: <b>{info['extractor']}</b>\n"
                f"• Автор: <b>{info['uploader']}</b>\n"
                f"• Длительность: <b>{info['duration_str']}</b>\n\n"
                f"Выберите формат загрузки:"
            )
            markup = _build_choice_keyboard(token, bool(info["thumbnail"]))
            bot.edit_message_text(text, message.chat.id, status_msg.message_id, reply_markup=markup)
        except Exception as e:
            err = str(e)[:280]
            bot.edit_message_text(
                f"❌ <b>Не удалось получить информацию по ссылке.</b>\n\n"
                f"<code>{err}</code>",
                message.chat.id,
                status_msg.message_id,
            )

    executor.submit(prepare_options)


@bot.callback_query_handler(func=lambda call: call.data.startswith("dl:"))
def handle_download_callback(call):
    if not is_authorized(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ Доступ запрещен", show_alert=True)
        return

    parts = call.data.split(":", 2)
    if len(parts) != 3:
        bot.answer_callback_query(call.id, "Некорректная команда")
        return

    _, dl_mode, token = parts
    entry = pending_urls.get(token)
    if not entry:
        bot.answer_callback_query(call.id, "Ссылка устарела — отправьте её заново", show_alert=True)
        return

    bot.answer_callback_query(call.id, "Запускаю загрузку...")
    executor.submit(
        _process_download_job,
        call.message.chat.id,
        call.message.message_id,
        entry["url"],
        dl_mode,
        entry.get("thumbnail", ""),
    )


@bot.message_handler(func=lambda m: True)
def handle_other(message):
    if not is_authorized(message.from_user.id):
        return
    bot.send_message(
        message.chat.id,
        "🔗 Отправьте ссылку на видео или музыку, и я скачаю её в нужном формате.",
        reply_markup=get_main_keyboard(message.from_user.id),
    )


if __name__ == "__main__":
    print("=" * 55, flush=True)
    print("  TELEGRAM MEDIA DOWNLOADER BOT (yt-dlp + ffmpeg)", flush=True)
    print("=" * 55, flush=True)
    print(f"Downloads dir: {config.PC_DOWNLOADS_DIR}", flush=True)
    print(f"Allowed IDs: {config.ALLOWED_USER_IDS} | ALLOW_ALL={config.ALLOW_ALL}", flush=True)
    print("Polling started...", flush=True)
    bot.infinity_polling(timeout=20, long_polling_timeout=10, skip_pending=True)
