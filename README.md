# Telegram Media Downloader Bot (`yt-dlp` + `ffmpeg`)

Личный Telegram-бот для скачивания видео, клипов, обложек и аудио (MP3) с YouTube, Shorts, TikTok, Instagram Reels, VK, Twitch, X (Twitter), SoundCloud и сотен других сайтов.

## Возможности
- **3 режима работы** прямо из меню бота:
  - `🎛 Спрашивать` — при отправке ссылки показывает карточку ролика и выбор формата.
  - `⚡ Авто-Видео` — мгновенно скачивает и отправляет видео в чат.
  - `🎧 Авто-MP3` — сразу извлекает аудиодорожку в MP3 (192 кбит/с).
- **Умное сжатие под лимит Telegram (< 50 МБ):** если видео тяжелее 48 МБ, бот автоматически сожмёт его через `ffmpeg` для отправки в чат и сохранит оригинал на сервере.
- **Приватность:** доступ можно ограничить только указанными Telegram ID (`ALLOWED_USER_IDS`).

---

## Переменные окружения (`.env`)

Создайте файл `.env` (на основе `.env.example`) или задайте переменные в панели хостинга:

```env
BOT_TOKEN=ваш_токен_от_BotFather
ALLOWED_USER_IDS=1399524277
ALLOW_ALL=false
YTDLP_PROXY=
```

---

## Развертывание на сервере (Linux VPS — Ubuntu / Debian)

1. Установите `git`, `python3`, `pip` и `ffmpeg`:
   ```bash
   sudo apt update && sudo apt install -y git python3 python3-pip python3-venv ffmpeg
   ```

2. Клонируйте репозиторий и перейдите в папку:
   ```bash
   git clone https://github.com/velikok/media-downloader-bot.git
   cd media-downloader-bot
   ```

3. Создайте виртуальное окружение и установите зависимости:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

4. Настройте `.env`:
   ```bash
   cp .env.example .env
   nano .env
   ```
   Вставьте ваш `BOT_TOKEN` и нужные `ALLOWED_USER_IDS`.

5. Запустите бота (например, через `screen` или `systemd`):
   ```bash
   python3 bot.py
   ```

### Запуск в фоне через `systemd` (рекомендуется для 24/7)
Создайте сервис `/etc/systemd/system/mediabot.service`:
```ini
[Unit]
Description=Telegram Media Downloader Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/root/media-downloader-bot
ExecStart=/root/media-downloader-bot/venv/bin/python -u /root/media-downloader-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```
Активируйте:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now mediabot
```

---

## Запуск через Docker

```bash
docker build -t media-downloader-bot .
docker run -d --name mediabot --restart unless-stopped --env-file .env media-downloader-bot
```
