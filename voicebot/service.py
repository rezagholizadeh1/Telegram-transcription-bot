"""The business rules, independent of Telegram: who may transcribe, what it costs, what is refunded.

Rules
* A premium subscriber transcribes without limit while the subscription is current.
* Everyone else spends one free credit per file; with none left they hit the paywall.
* The credit is spent *before* the work starts (so concurrent requests cannot overspend) and is
  refunded if the work fails or finds no speech, so users never pay for our failures.
"""
from __future__ import annotations

from dataclasses import dataclass

from .backends import Backend, NoSpeech, TranscriptionError
from .store import UserStore

LANG_CODES = {"fa": "fa-IR", "en": "en-US"}


@dataclass
class Outcome:
    status: str            # ok | paywall | too_large | no_speech | error
    text: str = ""
    detail: str = ""


class TranscriptionService:
    def __init__(self, store: UserStore, backend: Backend, max_file_bytes: int = 20 * 1024 * 1024):
        self.store, self.backend, self.max_file_bytes = store, backend, max_file_bytes

    def process(self, user_id: int, path: str, lang: str, file_size: int | None = None) -> Outcome:
        """Blocking; call it from a worker thread. ``lang`` is 'fa' or 'en'."""
        if file_size is not None and file_size > self.max_file_bytes:
            return Outcome("too_large")
        premium = self.store.is_premium_active(user_id)
        if not premium and not self.store.consume_credit(user_id):
            return Outcome("paywall")
        try:
            text = self.backend.transcribe(path, LANG_CODES.get(lang, "en-US"))
        except NoSpeech:
            self._refund(user_id, premium)
            self.store.log_event(user_id, "transcription_empty")
            return Outcome("no_speech")
        except TranscriptionError as exc:
            self._refund(user_id, premium)
            self.store.log_event(user_id, "transcription_failed", str(exc)[:200])
            return Outcome("error", detail=str(exc))
        except Exception as exc:  # never lose a user's credit to an unexpected bug
            self._refund(user_id, premium)
            self.store.log_event(user_id, "transcription_failed", f"unexpected: {exc}"[:200])
            return Outcome("error", detail="unexpected error")
        self.store.log_event(user_id, "transcription_ok", f"{len(text.split())} words")
        return Outcome("ok", text=text)

    def _refund(self, user_id: int, premium: bool) -> None:
        if not premium:
            self.store.refund_credit(user_id)
