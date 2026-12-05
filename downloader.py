import os
import re
import glob
import shutil
import subprocess
import yt_dlp
import config

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None


os.makedirs(config.PC_DOWNLOADS_DIR, exist_ok=True)
os.makedirs(config.TEMP_DIR, exist_ok=True)


def get_ffmpeg_path() -> str | None:
    """Возвращает путь к ffmpeg: системный или из пакета imageio-ffmpeg."""
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    if imageio_ffmpeg is not None:
        try:
            exe = imageio_ffmpeg.get_ffmpeg_exe()
            if exe and os.path.exists(exe):
                return exe
        except Exception:
            pass
    return None


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Очищает имя файла от запрещенных символов Windows."""
    cleaned = re.sub(r'[\\/*?:"<>|\r\n\t]+', "_", name or "media").strip(" ._")
    return (cleaned[:max_len] or "media").strip()


def format_duration(seconds) -> str:
    """Форматирует длительность в секунды -> MM:SS или HH:MM:SS."""
    if not seconds:
        return "—"
    total = int(seconds)
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _base_ydl_opts() -> dict:
    """Базовые общие параметры для yt-dlp."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "nocheckcertificate": True,
        "socket_timeout": 20,
        "retries": 3,
    }
    ffmpeg_exe = get_ffmpeg_path()
    if ffmpeg_exe:
        opts["ffmpeg_location"] = ffmpeg_exe
    if config.YTDLP_PROXY:
        opts["proxy"] = config.YTDLP_PROXY
    return opts


def fetch_media_info(url: str) -> dict:
    """Извлекает метаданные видео/аудио по ссылке без скачивания."""
    opts = _base_ydl_opts()
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if "entries" in info and info["entries"]:
            info = info["entries"][0]
        return {
            "title": info.get("title") or "Медиафайл",
            "uploader": info.get("uploader") or info.get("channel") or "Неизвестно",
            "duration": info.get("duration") or 0,
            "duration_str": format_duration(info.get("duration")),
            "thumbnail": info.get("thumbnail") or "",
            "extractor": info.get("extractor_key") or "Web",
            "webpage_url": info.get("webpage_url") or url,
        }


def _find_downloaded_file(directory: str, prefix: str) -> str | None:
    """Находит итоговый скачанный файл по префиксу задачи."""
    candidates = []
    for pat in (f"{prefix}.*", f"{prefix}_*"):
        candidates.extend(glob.glob(os.path.join(directory, pat)))
    candidates = [
        p for p in candidates
        if not p.endswith((".part", ".ytdl", ".temp")) and os.path.isfile(p)
    ]
    if not candidates:
        return None
    candidates.sort(key=os.path.getmtime, reverse=True)
    return candidates[0]


def get_video_dimensions_and_duration(file_path: str) -> tuple[int, int, int]:
    """Определяет (width, height, duration_sec) через ffmpeg -i без требования ffprobe."""
    ffmpeg_exe = get_ffmpeg_path()
    if not ffmpeg_exe:
        return 0, 0, 0
    try:
        res = subprocess.run(
            [ffmpeg_exe, "-i", file_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=15,
        )
        output = res.stderr or ""
        duration = 0
        dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", output)
        if dur_match:
            h, m, s = int(dur_match.group(1)), int(dur_match.group(2)), float(dur_match.group(3))
            duration = int(h * 3600 + m * 60 + s)

        width, height = 0, 0
        dim_match = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})(?:\s|,|\[)", output)
        if dim_match:
            width, height = int(dim_match.group(1)), int(dim_match.group(2))

        return width, height, duration
    except Exception:
        return 0, 0, 0


def compress_video_to_limit(
    input_path: str,
    output_path: str,
    target_mb: int = 46,
    duration_hint: int = 0,
) -> bool:
    """Сжимает видео через ffmpeg, чтобы гарантированно поместиться в лимит Telegram (<50 МБ)."""
    ffmpeg_exe = get_ffmpeg_path()
    if not ffmpeg_exe:
        return False
    try:
        duration = float(duration_hint or 0)
        if duration <= 0:
            _, _, probed_dur = get_video_dimensions_and_duration(input_path)
            duration = float(probed_dur or 60.0)

        total_kbps = int((target_mb * 8192) / duration * 0.92)
        audio_kbps = 96 if total_kbps > 350 else 64
        video_kbps = max(150, total_kbps - audio_kbps)

        cmd = [
            ffmpeg_exe, "-y", "-i", input_path,
            "-c:v", "libx264", "-preset", "veryfast",
            "-b:v", f"{video_kbps}k",
            "-maxrate", f"{int(video_kbps * 1.2)}k",
            "-bufsize", f"{video_kbps * 2}k",
            "-vf", "scale='min(1280,iw)':-2",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k",
            "-movflags", "+faststart",
            output_path,
        ]
        res = subprocess.run(cmd, capture_output=True, timeout=300)
        return res.returncode == 0 and os.path.exists(output_path)
    except Exception:
        return False


def download_media(url: str, mode: str, job_id: str) -> dict:
    """
    Скачивает медиа по ссылке.
    mode:
      - 'vid_tg': mp4 (H.264/AAC), оптимизированный под Telegram (с автосжатием если > 48 МБ)
      - 'vid_pc': максимальное качество в папку PC_DOWNLOADS_DIR
      - 'audio': mp3 192 kbps
    """
    is_pc = mode == "vid_pc"
    out_dir = config.PC_DOWNLOADS_DIR if is_pc else config.TEMP_DIR

    opts = _base_ydl_opts()

    if mode == "audio":
        opts["outtmpl"] = os.path.join(out_dir, f"{job_id}.%(ext)s")
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            },
            {"key": "FFmpegMetadata"},
        ]
    elif mode == "vid_pc":
        opts["outtmpl"] = os.path.join(out_dir, f"{job_id}_%(title).60s.%(ext)s")
        opts["format"] = "bestvideo+bestaudio/best"
        opts["merge_output_format"] = "mp4"
        opts["restrictfilenames"] = False
    else:
        opts["outtmpl"] = os.path.join(out_dir, f"{job_id}.%(ext)s")
        opts["format"] = (
            "bestvideo[vcodec^=avc][filesize<45M]+bestaudio[ext=m4a]/"
            "bestvideo[vcodec^=avc][height<=1080]+bestaudio[ext=m4a]/"
            "best[ext=mp4][filesize<48M]/"
            "bestvideo[height<=1080]+bestaudio/"
            "best[ext=mp4]/best"
        )
        opts["merge_output_format"] = "mp4"
        opts["postprocessor_args"] = {"merger": ["-movflags", "+faststart"]}

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if "entries" in info and info["entries"]:
            info = info["entries"][0]

    file_path = _find_downloaded_file(out_dir, job_id)
    if not file_path or not os.path.exists(file_path):
        raise FileNotFoundError("Не удалось найти скачанный файл после загрузки.")

    title = info.get("title") or "Видео"
    uploader = info.get("uploader") or info.get("channel") or ""
    duration = int(info.get("duration") or 0)
    size_mb = os.path.getsize(file_path) / (1024 * 1024)
    compressed = False

    if mode == "vid_tg" and size_mb > config.MAX_TG_FILE_MB:
        pc_backup = os.path.join(
            config.PC_DOWNLOADS_DIR,
            f"{sanitize_filename(title)}_{job_id}.mp4",
        )
        shutil.copy2(file_path, pc_backup)

        compressed_path = os.path.join(config.TEMP_DIR, f"{job_id}_compressed.mp4")
        if compress_video_to_limit(
            file_path,
            compressed_path,
            target_mb=config.MAX_TG_FILE_MB - 2,
            duration_hint=duration,
        ):
            try:
                os.remove(file_path)
            except OSError:
                pass
            file_path = compressed_path
            size_mb = os.path.getsize(file_path) / (1024 * 1024)
            compressed = True
        else:
            return {
                "file_path": pc_backup,
                "title": title,
                "uploader": uploader,
                "duration": duration,
                "size_mb": size_mb,
                "too_large_for_tg": True,
                "compressed": False,
            }

    return {
        "file_path": file_path,
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "size_mb": size_mb,
        "too_large_for_tg": False,
        "compressed": compressed,
    }


def cleanup_temp_files(prefix: str) -> None:
    """Удаляет временные файлы конкретной задачи."""
    for path in glob.glob(os.path.join(config.TEMP_DIR, f"{prefix}*")):
        try:
            os.remove(path)
        except OSError:
            pass
