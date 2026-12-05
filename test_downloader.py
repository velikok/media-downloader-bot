import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Временно подставим фиктивный токен, если .env отсутствует в среде CI
if not os.getenv("BOT_TOKEN"):
    os.environ["BOT_TOKEN"] = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"

import config
import downloader

if not config.BOT_TOKEN:
    config.BOT_TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"

import bot


class TestDownloaderHelpers(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(downloader.sanitize_filename('test:video/name*?.mp4'), "test_video_name_.mp4")
        self.assertEqual(downloader.sanitize_filename("   "), "media")

    def test_find_downloaded_file_patterns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tg_file = os.path.join(tmpdir, "job123.mp4")
            pc_file = os.path.join(tmpdir, "job456_Cool_Video.mp4")
            part_file = os.path.join(tmpdir, "job456_Cool_Video.mp4.part")
            for p in (tg_file, pc_file, part_file):
                with open(p, "w", encoding="utf-8") as f:
                    f.write("data")
            self.assertEqual(downloader._find_downloaded_file(tmpdir, "job123"), tg_file)
            self.assertEqual(downloader._find_downloaded_file(tmpdir, "job456"), pc_file)

    def test_format_duration(self):
        self.assertEqual(downloader.format_duration(None), "—")
        self.assertEqual(downloader.format_duration(65), "1:05")
        self.assertEqual(downloader.format_duration(3661), "1:01:01")

    def test_ffmpeg_available(self):
        exe = downloader.get_ffmpeg_path()
        self.assertIsNotNone(exe)
        self.assertTrue(os.path.exists(exe))

    def test_authorization(self):
        orig_ids = config.ALLOWED_USER_IDS
        orig_allow_all = config.ALLOW_ALL
        try:
            config.ALLOWED_USER_IDS = [1399524277]
            config.ALLOW_ALL = False
            self.assertTrue(bot.is_authorized(1399524277))
            self.assertFalse(bot.is_authorized(999999999))
        finally:
            config.ALLOWED_USER_IDS = orig_ids
            config.ALLOW_ALL = orig_allow_all

    def test_mode_switching_and_handlers(self):
        bot.bot.send_message = MagicMock()
        bot.bot.edit_message_text = MagicMock()
        bot.bot.answer_callback_query = MagicMock()

        user = MagicMock(id=1399524277, first_name="Кирилл")
        chat = MagicMock(id=1399524277)

        msg_start = MagicMock(text="/start", from_user=user, chat=chat)
        bot.handle_start(msg_start)
        self.assertTrue(bot.bot.send_message.called)

        self.assertEqual(bot.get_mode(1399524277), "ask")
        bot.handle_switch_mode(MagicMock(text="🎛 Режим: Спрашивать", from_user=user, chat=chat))
        self.assertEqual(bot.get_mode(1399524277), "auto_video")
        bot.handle_switch_mode(MagicMock(text="⚡ Режим: Авто-Видео", from_user=user, chat=chat))
        self.assertEqual(bot.get_mode(1399524277), "auto_audio")
        bot.handle_switch_mode(MagicMock(text="🎧 Режим: Авто-MP3", from_user=user, chat=chat))
        self.assertEqual(bot.get_mode(1399524277), "ask")

        bot.handle_pc_folder(MagicMock(text="📁 Папка загрузок", from_user=user, chat=chat))
        bot.handle_stats(MagicMock(text="📊 Статистика", from_user=user, chat=chat))
        bot.handle_sites(MagicMock(text="🌐 Поддерживаемые сайты", from_user=user, chat=chat))

    def test_url_regex_detection(self):
        text = "Глянь видос https://www.youtube.com/shorts/dQw4w9WgXcQ огонь"
        m = bot.URL_REGEX.search(text)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(0), "https://www.youtube.com/shorts/dQw4w9WgXcQ")

    def test_callback_token_validation(self):
        bot.bot.answer_callback_query = MagicMock()
        user = MagicMock(id=1399524277)
        chat = MagicMock(id=1399524277)
        call_expired = MagicMock(
            id="cb1",
            data="dl:vid_tg:notfound",
            from_user=user,
            message=MagicMock(chat=chat, message_id=10),
        )
        bot.handle_download_callback(call_expired)
        bot.bot.answer_callback_query.assert_called_with(
            "cb1", "Ссылка устарела — отправьте её заново", show_alert=True
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
