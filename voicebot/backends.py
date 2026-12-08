"""Transcription back ends. The bot only knows this tiny interface:

    backend.transcribe(path, language) -> text

* ``google``  - the free recogniser through the companion *free-transcribing-text* package (chunked, parallel).
* ``whisper`` - local OpenAI Whisper models through ``faster-whisper`` (needs more CPU/RAM, no per-minute fee).
* ``demo``    - placeholder text, to try the bot without any recogniser.

Heavy libraries are imported lazily so the rest of the bot (and the tests) run without them.
"""
from __future__ import annotations

import threading
from typing import Protocol


class TranscriptionError(Exception):
    """The recording could not be transcribed (service down, unreadable file, ...)."""


class NoSpeech(TranscriptionError):
    """The recording was processed but contained no recognisable speech."""


class Backend(Protocol):
    name: str

    def transcribe(self, path: str, language: str) -> str: ...


class GoogleBackend:
    name = "google"

    def __init__(self, workers: int = 4):
        self.workers = workers

    def transcribe(self, path: str, language: str) -> str:
        try:
            from transcriber import GoogleWebSpeech, transcribe_file
        except ImportError as exc:
            raise TranscriptionError(
                "The 'transcriber' package is missing. Install it with: "
                "pip install git+https://github.com/rezagholizadeh1/free-transcribing-text.git") from exc
        try:
            t = transcribe_file(path, GoogleWebSpeech(), language=language, workers=self.workers)
        except Exception as exc:  # unreadable file, ffmpeg missing, ...
            raise TranscriptionError(f"could not read the recording: {exc}") from exc
        s = t.summary()
        if s["ok"] == 0:
            if s["error"]:
                raise TranscriptionError("the recognition service could not be reached")
            raise NoSpeech("no speech recognised")
        return t.to_text(mark_gaps=True)


class WhisperBackend:
    """Loads the model once, on first use, and reuses it for every request."""

    name = "whisper"
    _lock = threading.Lock()

    def __init__(self, model_size: str = "base", device: str = "cpu", compute_type: str = "int8"):
        self.model_size, self.device, self.compute_type = model_size, device, compute_type
        self._model = None

    def _load(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel
                self._model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type)
        return self._model

    def transcribe(self, path: str, language: str) -> str:
        try:
            segments, _info = self._load().transcribe(
                path, language=language.split("-")[0] if language else None, beam_size=5,
                vad_filter=True, vad_parameters={"min_silence_duration_ms": 500})
            text = " ".join(s.text.strip() for s in segments).strip()
        except ImportError as exc:
            raise TranscriptionError("faster-whisper is not installed (pip install faster-whisper)") from exc
        except Exception as exc:
            raise TranscriptionError(f"whisper failed: {exc}") from exc
        if not text:
            raise NoSpeech("no speech recognised")
        return text


class DemoBackend:
    name = "demo"

    def transcribe(self, path: str, language: str) -> str:
        return f"[demo transcription in {language}: connect a real backend with TRANSCRIPTION_BACKEND]"


def make_backend(name: str, whisper_model: str = "base") -> Backend:
    if name == "google":
        return GoogleBackend()
    if name == "whisper":
        return WhisperBackend(whisper_model)
    if name == "demo":
        return DemoBackend()
    raise ValueError(f"Unknown backend '{name}'. Choose google, whisper or demo.")
