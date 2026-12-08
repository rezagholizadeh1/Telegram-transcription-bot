import asyncio
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from voicebot.config import Settings
from voicebot.handlers import BotHandlers, extract_media
from voicebot.service import TranscriptionService
from voicebot.store import UserStore
from voicebot.webapp.auth import InvalidInitData, sign_init_data, verify_init_data
from voicebot.webapp.server import create_app

TOKEN = "123456:TEST-TOKEN-NOT-REAL"


class FakeBackend:
    name = "fake"

    def __init__(self, text="transcribed text"):
        self.text = text

    def transcribe(self, path, language):
        return self.text


@pytest.fixture
def env(tmp_path):
    settings = Settings(bot_token=TOKEN, admin_id=42, db_path=str(tmp_path / "db.sqlite"), max_file_mb=1,
                        card_number="0000-1111-2222-3333", admin_username="@admin", usdt_address="TTEST")
    store = UserStore(settings.db_path, settings.free_credits)
    store.init()
    service = TranscriptionService(store, FakeBackend(), settings.max_file_bytes)
    return settings, store, service


def fields(user_id=7, age=0):
    return {"auth_date": str(int(time.time()) - age), "query_id": "AAA",
            "user": f'{{"id":{user_id},"first_name":"Test","username":"tester"}}'}


# ------------------------------------------------------- initData signature
def test_valid_init_data_is_accepted():
    user = verify_init_data(sign_init_data(fields(7), TOKEN), TOKEN)
    assert user["id"] == 7 and user["username"] == "tester"


def test_tampered_or_foreign_init_data_is_rejected():
    good = sign_init_data(fields(7), TOKEN)
    with pytest.raises(InvalidInitData, match="signature"):
        verify_init_data(good.replace("%22id%22%3A7", "%22id%22%3A8"), TOKEN)      # claims to be user 8
    with pytest.raises(InvalidInitData, match="signature"):
        verify_init_data(good, "999:OTHER-BOT")                                     # signed for another bot
    with pytest.raises(InvalidInitData):
        verify_init_data("", TOKEN)
    with pytest.raises(InvalidInitData, match="hash"):
        verify_init_data("auth_date=1&user=%7B%7D", TOKEN)


def test_stale_init_data_is_rejected():
    with pytest.raises(InvalidInitData, match="expired"):
        verify_init_data(sign_init_data(fields(7, age=3 * 86400), TOKEN), TOKEN)


# ------------------------------------------------------------- web endpoint
def test_api_requires_telegram_signature(env):
    client = TestClient(create_app(*env))
    r = client.post("/api/transcribe", files={"audio": ("v.webm", b"abc")}, data={"language": "en"})
    assert r.status_code == 401


def test_api_transcribes_and_spends_a_credit(env):
    settings, store, service = env
    client = TestClient(create_app(settings, store, service))
    header = {"X-Telegram-Init-Data": sign_init_data(fields(7), TOKEN)}
    r = client.post("/api/transcribe", headers=header, files={"audio": ("v.webm", b"abc")}, data={"language": "fa"})
    assert r.json() == {"success": True, "text": "transcribed text"}
    assert store.get_user(7)["free_credits"] == settings.free_credits - 1


def test_api_paywall_and_size_limit(env):
    settings, store, service = env
    client = TestClient(create_app(settings, store, service))
    header = {"X-Telegram-Init-Data": sign_init_data(fields(7), TOKEN)}
    big = client.post("/api/transcribe", headers=header, files={"audio": ("v.webm", b"x" * (2 * 1024 * 1024))})
    assert big.json()["success"] is False and "too large" in big.json()["detail"].lower()
    store.add_user_if_not_exists(7, "t", "T")
    for _ in range(settings.free_credits):
        store.consume_credit(7)
    r = client.post("/api/transcribe", headers=header, files={"audio": ("v.webm", b"abc")})
    assert r.json()["success"] is False and "plan" in r.json()["detail"]


def test_index_page_is_served(env):
    r = TestClient(create_app(*env)).get("/")
    assert r.status_code == 200 and "X-Telegram-Init-Data" in r.text


# ------------------------------------------------------------ chat handlers
def _msg(**kw):
    base = dict(voice=None, audio=None, video=None, document=None)
    base.update(kw)
    return NS(**base)


def test_extract_media():
    assert extract_media(_msg(voice=NS(file_id="a", file_size=10))) == ("a", "ogg", 10)
    assert extract_media(_msg(video=NS(file_id="v", file_size=None))) == ("v", "mp4", 0)
    assert extract_media(_msg(document=NS(file_id="d", file_name="Interview.M4A", file_size=5))) == ("d", "m4a", 5)
    assert extract_media(_msg(document=NS(file_id="d", file_name=None, file_size=5)))[1] == "dat"   # no crash on missing name
    assert extract_media(_msg(document=NS(file_id="d", file_name="x.../../etc", file_size=1)))[1] == "etc"  # sanitised
    assert extract_media(_msg()) is None


def _update(uid, message):
    return NS(effective_user=NS(id=uid, username="u", first_name="U"), message=message, callback_query=None)


def _ctx(args=None):
    bot = MagicMock()
    tg_file = MagicMock()
    tg_file.download_to_drive = AsyncMock()
    bot.get_file = AsyncMock(return_value=tg_file)
    bot.send_message = AsyncMock()
    return NS(bot=bot, args=args or [])


def _chat_message(voice=None, text=None):
    status = MagicMock()
    status.edit_text = AsyncMock()
    m = MagicMock()
    m.voice, m.audio, m.video, m.document, m.text = voice, None, None, None, text
    m.reply_text = AsyncMock(return_value=status)
    m.reply_document = AsyncMock()
    return m, status


def test_media_flow_success_and_paywall(env):
    settings, store, service = env
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    msg, status = _chat_message(voice=NS(file_id="f", file_size=100))
    asyncio.run(h.handle_media(_update(7, msg), _ctx()))
    assert "transcribed text" in status.edit_text.call_args.args[0]
    assert store.get_user(7)["free_credits"] == settings.free_credits - 1

    for _ in range(settings.free_credits):
        store.consume_credit(7)
    msg2, status2 = _chat_message(voice=NS(file_id="f", file_size=100))
    asyncio.run(h.handle_media(_update(7, msg2), _ctx()))
    assert "free transcriptions" in status2.edit_text.call_args.args[0]


def test_long_transcript_is_sent_as_a_file_not_truncated(env):
    settings, store, _ = env
    long_text = "word " * 2000
    service = TranscriptionService(store, FakeBackend(long_text), settings.max_file_bytes)
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    msg, _ = _chat_message(voice=NS(file_id="f", file_size=100))
    asyncio.run(h.handle_media(_update(7, msg), _ctx()))
    sent = msg.reply_document.call_args.kwargs
    assert sent["document"].decode() == long_text and sent["filename"] == "transcription.txt"


def test_oversized_upload_is_refused_before_download(env):
    settings, store, service = env
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    msg, _ = _chat_message(voice=NS(file_id="f", file_size=settings.max_file_bytes + 1))
    ctx = _ctx()
    asyncio.run(h.handle_media(_update(7, msg), ctx))
    ctx.bot.get_file.assert_not_called()
    assert "too large" in msg.reply_text.call_args.args[0].lower()


def test_upgrade_command_is_admin_only_and_notifies_user(env):
    settings, store, service = env
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    msg, _ = _chat_message()
    asyncio.run(h.upgrade(_update(999, msg), _ctx(["7", "3"])))           # not the admin
    assert not store.is_premium_active(7) and not msg.reply_text.called
    asyncio.run(h.upgrade(_update(42, msg), _ctx(["7", "3"])))
    assert store.is_premium_active(7)
    ctx = _ctx(["7", "1"])
    asyncio.run(h.upgrade(_update(42, msg), ctx))
    assert ctx.bot.send_message.call_args.kwargs["chat_id"] == 7           # user told about the upgrade
    asyncio.run(h.upgrade(_update(42, msg), _ctx(["oops"])))
    assert "Usage" in msg.reply_text.call_args.args[0]
    asyncio.run(h.upgrade(_update(42, msg), _ctx(["12345", "1"])))
    assert "never started" in msg.reply_text.call_args.args[0]


def test_menu_status_and_help(env):
    settings, store, service = env
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    msg, _ = _chat_message(text="👤 Current Subscription")
    asyncio.run(h.handle_text(_update(7, msg), _ctx()))
    assert "Free tier" in msg.reply_text.call_args.args[0]
    store.grant_premium(7, 1)
    asyncio.run(h.handle_text(_update(7, msg), _ctx()))
    assert "Premium" in msg.reply_text.call_args.args[0]


def test_payment_instructions_use_configuration_not_hardcoded_values(env):
    settings, store, service = env
    h = BotHandlers(settings, store, service)
    store.add_user_if_not_exists(7, "u", "U")
    q = MagicMock(); q.answer = AsyncMock(); q.edit_message_text = AsyncMock(); q.data = "pay_card_3"
    upd = NS(effective_user=NS(id=7, username="u", first_name="U"), callback_query=q, message=None)
    asyncio.run(h.handle_callback(upd, _ctx()))
    text = q.edit_message_text.call_args.args[0]
    assert settings.card_number in text and "@admin" in text and "7" in text
    assert store.get_user(7)["pending_plan"] == "3"
    unconfigured = BotHandlers(Settings(bot_token="x", admin_id=1, db_path=settings.db_path), store, service)
    asyncio.run(unconfigured.handle_callback(upd, _ctx()))
    assert "not configured" in q.edit_message_text.call_args.args[0]


def test_application_wires_up_all_handlers(env, tmp_path):
    from voicebot.app import build_application
    settings = Settings(bot_token=TOKEN, admin_id=42, db_path=str(tmp_path / "app.db"), backend="demo")
    app = build_application(settings)
    assert sum(len(v) for v in app.handlers.values()) == 6       # start, upgrade, stats, callbacks, text, media
