import sqlite3
import sys
import threading
import types
from datetime import datetime, timedelta

import pytest

from voicebot.backends import (DemoBackend, GoogleBackend, NoSpeech, TranscriptionError, WhisperBackend,
                               make_backend)
from voicebot.billing import PLANS, make_plan, persian_digits, plan_label
from voicebot.config import ConfigError, Settings
from voicebot.i18n import TEXTS, menu_labels, t
from voicebot.service import TranscriptionService
from voicebot.store import UserStore


class Clock:
    def __init__(self, now=datetime(2026, 1, 1, 12, 0)):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    s = UserStore(str(tmp_path / "t.db"), free_credits=5, clock=clock)
    s.init()
    s.add_user_if_not_exists(1, "alice", "Alice")
    return s


# ------------------------------------------------------------------ store
def test_new_user_gets_default_credits_and_is_not_duplicated(store):
    u = store.get_user(1)
    assert u["free_credits"] == 5 and u["lang"] == "en" and not u["is_premium"]
    assert store.add_user_if_not_exists(1, "other", "Other") is False
    assert store.get_user(1)["username"] == "alice"
    assert store.get_user(999) is None


def test_consume_credit_is_atomic_under_concurrency(store):
    wins = []
    def worker():
        wins.append(store.consume_credit(1))
    threads = [threading.Thread(target=worker) for _ in range(25)]
    [t_.start() for t_ in threads]
    [t_.join() for t_ in threads]
    assert sum(wins) == 5 and store.get_user(1)["free_credits"] == 0
    assert store.consume_credit(1) is False


def test_refund_credit(store):
    store.consume_credit(1)
    store.refund_credit(1)
    assert store.get_user(1)["free_credits"] == 5


def test_set_field_whitelist(store):
    store.set_field(1, "lang", "fa")
    assert store.get_user(1)["lang"] == "fa"
    with pytest.raises(ValueError):
        store.set_field(1, "user_id; DROP TABLE users", 1)
    with pytest.raises(ValueError):
        store.set_field(1, "expire_date", "2099-01-01")   # only grant_premium may change this


def test_premium_lifecycle_and_extension(store, clock):
    exp1 = store.grant_premium(1, 1)
    assert exp1 == clock.now + timedelta(days=30) and store.is_premium_active(1)
    clock.advance(days=10)
    exp2 = store.grant_premium(1, 3)                      # paying early extends, never wastes days
    assert exp2 == exp1 + timedelta(days=90)
    clock.advance(days=200)
    assert store.is_premium_active(1) is False            # expired -> downgraded
    assert store.get_user(1)["is_premium"] == 0
    exp3 = store.grant_premium(1, 1)                      # lapsed users restart from now
    assert exp3 == clock.now + timedelta(days=30)


def test_grant_premium_unknown_user(store):
    with pytest.raises(KeyError):
        store.grant_premium(404, 1)


def test_migration_from_old_schema_keeps_data(tmp_path, clock):
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE users (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
                   lang TEXT DEFAULT 'en', seen_intro INTEGER DEFAULT 0, free_credits INTEGER DEFAULT 5,
                   is_premium INTEGER DEFAULT 0, pending_plan TEXT)""")
    con.execute("INSERT INTO users (user_id, username, free_credits) VALUES (7, 'old', 2)")
    con.commit(); con.close()
    s = UserStore(path, clock=clock)
    s.init(); s.init()                                     # idempotent
    u = s.get_user(7)
    assert u["free_credits"] == 2 and "expire_date" in u
    assert s.grant_premium(7, 1) > clock.now


def test_works_on_empty_database_without_prior_migration(tmp_path, clock):
    s = UserStore(str(tmp_path / "new.db"), clock=clock)
    s.init()
    s.add_user_if_not_exists(1, None, None)
    s.grant_premium(1, 1)


def test_funnel_stats(store, clock):
    store.add_user_if_not_exists(2, "b", "B")
    store.add_user_if_not_exists(3, "c", "C")
    store.log_event(1, "transcription_ok"); store.log_event(1, "transcription_ok")
    store.log_event(2, "transcription_ok"); store.log_event(3, "transcription_failed")
    for _ in range(5):
        store.consume_credit(2)
    store.grant_premium(2, 1)
    s = store.funnel_stats()
    assert s == {"users": 3, "tried_once": 2, "used_all_free_credits": 1, "ever_premium": 1,
                 "premium_now": 1, "transcriptions": 3, "failures": 1}


def test_export_csv(store, tmp_path):
    out = tmp_path / "u.csv"
    assert store.export_users_csv(str(out)) == 1
    assert "alice" in out.read_text(encoding="utf-8-sig") and "user_id" in out.read_text(encoding="utf-8-sig")


# ---------------------------------------------------------------- billing
def test_price_list_matches_published_prices():
    assert [PLANS[m].usd for m in (1, 3, 6, 12)] == [5, 14, 28, 56]
    assert [PLANS[m].toman for m in (1, 3, 6, 12)] == [250_000, 700_000, 1_400_000, 2_800_000]
    assert PLANS[1].effective_discount == 0
    assert 0.05 < PLANS[12].effective_discount < 0.08
    assert PLANS[12].usd_per_month < PLANS[1].usd_per_month


def test_plan_labels():
    assert plan_label("en", 3) == "3 Months - $14 (6% off)"
    assert plan_label("en", 1) == "1 Month - $5"
    assert plan_label("fa", 12) == "۱ سال - ۲,۸۰۰,۰۰۰ تومان (۶٪ تخفیف)"
    assert persian_digits("2026") == "۲۰۲۶"
    with pytest.raises(ValueError):
        make_plan(0)


# --------------------------------------------------------------- service
class Backend:
    name = "fake"

    def __init__(self, result="hello world", raises=None):
        self.result, self.raises, self.calls = result, raises, []

    def transcribe(self, path, language):
        self.calls.append((path, language))
        if self.raises:
            raise self.raises
        return self.result


def make_service(store, **kw):
    backend = Backend(**kw)
    return TranscriptionService(store, backend, max_file_bytes=1000), backend


def test_free_user_spends_one_credit_per_file(store):
    svc, backend = make_service(store)
    out = svc.process(1, "a.ogg", "fa", 10)
    assert out.status == "ok" and out.text == "hello world"
    assert store.get_user(1)["free_credits"] == 4
    assert backend.calls == [("a.ogg", "fa-IR")]


def test_paywall_when_credits_exhausted(store):
    svc, backend = make_service(store)
    for _ in range(5):
        svc.process(1, "a.ogg", "en", 10)
    out = svc.process(1, "a.ogg", "en", 10)
    assert out.status == "paywall" and len(backend.calls) == 5


def test_premium_user_is_not_charged_and_not_limited(store):
    store.grant_premium(1, 1)
    svc, _ = make_service(store)
    for _ in range(8):
        assert svc.process(1, "a.ogg", "en", 10).status == "ok"
    assert store.get_user(1)["free_credits"] == 5


def test_expired_premium_falls_back_to_credits(store, clock):
    store.grant_premium(1, 1)
    clock.advance(days=31)
    svc, _ = make_service(store)
    svc.process(1, "a.ogg", "en", 10)
    assert store.get_user(1)["free_credits"] == 4


@pytest.mark.parametrize("exc,status", [(NoSpeech("x"), "no_speech"), (TranscriptionError("down"), "error"),
                                         (RuntimeError("bug"), "error")])
def test_user_is_never_charged_for_failures(store, exc, status):
    svc, _ = make_service(store, raises=exc)
    assert svc.process(1, "a.ogg", "en", 10).status == status
    assert store.get_user(1)["free_credits"] == 5


def test_oversized_file_rejected_without_charge_or_work(store):
    svc, backend = make_service(store)
    assert svc.process(1, "a.ogg", "en", 5000).status == "too_large"
    assert store.get_user(1)["free_credits"] == 5 and not backend.calls


def test_events_are_logged(store):
    svc, _ = make_service(store)
    svc.process(1, "a.ogg", "en", 10)
    make_service(store, raises=TranscriptionError("down"))[0].process(1, "a.ogg", "en", 10)
    s = store.funnel_stats()
    assert s["transcriptions"] == 1 and s["failures"] == 1


# --------------------------------------------------------------- backends
def test_make_backend():
    assert make_backend("demo").name == "demo"
    assert make_backend("google").name == "google"
    assert make_backend("whisper", "tiny").model_size == "tiny"
    with pytest.raises(ValueError):
        make_backend("nope")
    assert "demo" in DemoBackend().transcribe("x", "en-US")


def _fake_transcriber(summary, text="some text"):
    mod = types.ModuleType("transcriber")
    class GoogleWebSpeech: ...
    class T:
        def summary(self): return summary
        def to_text(self, mark_gaps=False): return text
    mod.GoogleWebSpeech = GoogleWebSpeech
    mod.transcribe_file = lambda path, engine, **kw: T()
    return mod


def test_google_backend_outcomes(monkeypatch):
    monkeypatch.setitem(sys.modules, "transcriber", _fake_transcriber({"ok": 2, "error": 1}))
    assert GoogleBackend().transcribe("f", "en-US") == "some text"
    monkeypatch.setitem(sys.modules, "transcriber", _fake_transcriber({"ok": 0, "error": 3}))
    with pytest.raises(TranscriptionError):
        GoogleBackend().transcribe("f", "en-US")
    monkeypatch.setitem(sys.modules, "transcriber", _fake_transcriber({"ok": 0, "error": 0}))
    with pytest.raises(NoSpeech):
        GoogleBackend().transcribe("f", "en-US")


def test_google_backend_explains_missing_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "transcriber", None)       # makes the import fail
    with pytest.raises(TranscriptionError, match="free-transcribing-text"):
        GoogleBackend().transcribe("f", "en-US")


def test_whisper_backend_with_fake_model(monkeypatch):
    mod = types.ModuleType("faster_whisper")
    seen = {}
    class Seg:
        def __init__(self, t): self.text = t
    class WhisperModel:
        loads = 0
        def __init__(self, *a, **k): WhisperModel.loads += 1
        def transcribe(self, path, **k):
            seen.update(k)
            return [Seg(" first "), Seg("second ")], None
    mod.WhisperModel = WhisperModel
    monkeypatch.setitem(sys.modules, "faster_whisper", mod)
    b = WhisperBackend("tiny")
    assert b.transcribe("f", "fa-IR") == "first second"
    b.transcribe("f", "fa-IR")
    assert WhisperModel.loads == 1 and seen["language"] == "fa"      # loaded once, language code trimmed


# ----------------------------------------------------------------- config
def test_settings_from_env():
    s = Settings.from_env({"BOT_TOKEN": "x", "ADMIN_ID": "42", "FREE_CREDITS": "3", "PROXY_URL": ""})
    assert (s.bot_token, s.admin_id, s.free_credits, s.proxy_url, s.max_file_bytes) == ("x", 42, 3, None, 20 * 1024 * 1024)


@pytest.mark.parametrize("env", [{}, {"BOT_TOKEN": "x"}, {"BOT_TOKEN": "x", "ADMIN_ID": "@me"},
                                 {"BOT_TOKEN": "x", "ADMIN_ID": "1", "FREE_CREDITS": "many"}])
def test_settings_errors_are_explained(env):
    with pytest.raises(ConfigError):
        Settings.from_env(env)


# ------------------------------------------------------------------- i18n
def test_every_english_text_has_a_persian_version_with_same_placeholders():
    import re
    assert set(TEXTS["en"]) == set(TEXTS["fa"])
    for key in TEXTS["en"]:
        ph = lambda s: set(re.findall(r"\{(\w+)\}", s))
        assert ph(TEXTS["en"][key]) == ph(TEXTS["fa"][key]), key
    assert t("xx", "paywall") == TEXTS["en"]["paywall"]
    assert len(menu_labels("btn_plans")) == 2
