"""Settings come from environment variables (or a local ``.env`` file). Nothing secret lives in the code."""
from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    """A required setting is missing or malformed."""


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_id: int
    db_path: str = "bot_database.db"
    proxy_url: str | None = None          # only for reaching Telegram (e.g. socks5://127.0.0.1:1080)
    backend: str = "google"               # google | whisper | demo
    whisper_model: str = "base"
    free_credits: int = 5
    max_file_mb: int = 20                 # Telegram's own download limit for bots is 20 MB
    admin_username: str = ""              # shown to users who must send a payment receipt
    card_number: str = ""
    usdt_address: str = ""
    webapp_origin: str | None = None      # origin allowed to call the web-app API (CORS)

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Settings":
        env = os.environ if env is None else env
        token = env.get("BOT_TOKEN", "").strip()
        if not token:
            raise ConfigError("BOT_TOKEN is not set. Create a bot with @BotFather and put its token in .env")
        try:
            admin_id = int(env.get("ADMIN_ID", "").strip())
        except ValueError:
            raise ConfigError("ADMIN_ID must be your numeric Telegram user id (not a @username)") from None
        try:
            free = int(env.get("FREE_CREDITS", "5"))
            max_mb = int(env.get("MAX_FILE_MB", "20"))
        except ValueError:
            raise ConfigError("FREE_CREDITS and MAX_FILE_MB must be whole numbers") from None
        return cls(
            bot_token=token, admin_id=admin_id,
            db_path=env.get("DB_PATH", "bot_database.db"),
            proxy_url=env.get("PROXY_URL") or None,
            backend=env.get("TRANSCRIPTION_BACKEND", "google").strip().lower(),
            whisper_model=env.get("WHISPER_MODEL", "base"),
            free_credits=free, max_file_mb=max_mb,
            admin_username=env.get("ADMIN_USERNAME", ""),
            card_number=env.get("CARD_NUMBER", ""),
            usdt_address=env.get("USDT_ADDRESS", ""),
            webapp_origin=env.get("WEBAPP_ORIGIN") or None,
        )
