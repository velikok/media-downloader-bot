import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv(env_path: str) -> None:
    """Загружает переменные из локального .env файла, не перезаписывая системные переменные."""
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


_load_dotenv(os.path.join(BASE_DIR, ".env"))

# Токен Telegram-бота (передается через .env или переменные окружения сервера)
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Разрешенные Telegram ID через запятую (например: "1399524277,987654321")
_raw_ids = os.getenv("ALLOWED_USER_IDS", "").strip()
ALLOWED_USER_IDS = [int(x.strip()) for x in _raw_ids.split(",") if x.strip().isdigit()]

# Если ALLOW_ALL=true (или не задан ALLOWED_USER_IDS), ботом смогут пользоваться все
_allow_all_env = os.getenv("ALLOW_ALL", "").strip().lower()
if _allow_all_env:
    ALLOW_ALL = _allow_all_env in ("1", "true", "yes", "on")
else:
    ALLOW_ALL = len(ALLOWED_USER_IDS) == 0

# Папка для сохранения файлов в максимальном качестве (по умолчанию ./downloads)
PC_DOWNLOADS_DIR = os.getenv("PC_DOWNLOADS_DIR", os.path.join(BASE_DIR, "downloads")).strip()

# Временная папка для скачивания перед отправкой в Telegram
TEMP_DIR = os.path.join(BASE_DIR, "temp_downloads")

# Лимит Telegram Bot API на отправку файла (небольшой запас до 50 МБ)
MAX_TG_FILE_MB = int(os.getenv("MAX_TG_FILE_MB", "48"))

# Опциональный прокси для yt-dlp (например, "http://127.0.0.1:2080")
YTDLP_PROXY = os.getenv("YTDLP_PROXY", "").strip()
