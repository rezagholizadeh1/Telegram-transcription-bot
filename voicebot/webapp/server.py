"""Mini App back end: record in the browser inside Telegram, transcribe on the server.

Uses the same user database, credits and rules as the chat bot, and refuses requests whose
Telegram signature does not verify.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..config import Settings
from ..service import TranscriptionService
from ..store import UserStore
from .auth import InvalidInitData, verify_init_data

INDEX = Path(__file__).with_name("index.html")


def create_app(settings: Settings, store: UserStore, service: TranscriptionService) -> FastAPI:
    app = FastAPI(title="Voice transcriber Mini App")
    if settings.webapp_origin:
        app.add_middleware(CORSMiddleware, allow_origins=[settings.webapp_origin], allow_methods=["POST"],
                           allow_headers=["X-Telegram-Init-Data"])

    @app.get("/")
    def page():
        return FileResponse(INDEX)

    @app.post("/api/transcribe")
    async def transcribe(audio: UploadFile = File(...), language: str = Form("en"),
                         x_telegram_init_data: str = Header("")):
        try:
            user = verify_init_data(x_telegram_init_data, settings.bot_token)
        except InvalidInitData as exc:
            raise HTTPException(status_code=401, detail=f"Unauthorised: {exc}") from exc
        lang = "fa" if language.lower().startswith("fa") else "en"
        data = await audio.read()
        if len(data) > settings.max_file_bytes:
            return {"success": False, "detail": f"File too large (max {settings.max_file_mb} MB)."}
        store.add_user_if_not_exists(user["id"], user.get("username"), user.get("first_name"))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voice.webm"
            path.write_bytes(data)
            outcome = await run_in_threadpool(service.process, user["id"], str(path), lang, len(data))

        if outcome.status == "ok":
            return {"success": True, "text": outcome.text}
        messages = {"paywall": "You have used all free transcriptions. Please choose a plan in the bot.",
                    "no_speech": "No speech detected. You were not charged.",
                    "too_large": "File too large."}
        return {"success": False, "detail": messages.get(outcome.status, "Transcription failed. You were not charged.")}

    return app
