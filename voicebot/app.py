"""Entry point:  python -m voicebot"""
from __future__ import annotations

from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from .backends import make_backend
from .config import Settings
from .handlers import BotHandlers
from .service import TranscriptionService
from .store import UserStore

BACKUP_INTERVAL_S = 6 * 60 * 60


def build_application(settings: Settings) -> Application:
    store = UserStore(settings.db_path, settings.free_credits)
    store.init()
    service = TranscriptionService(store, make_backend(settings.backend, settings.whisper_model),
                                   settings.max_file_bytes)
    h = BotHandlers(settings, store, service)

    builder = Application.builder().token(settings.bot_token)
    if settings.proxy_url:  # only Telegram traffic goes through the proxy
        builder = builder.proxy(settings.proxy_url).get_updates_proxy(settings.proxy_url)
    app = builder.build()

    app.add_handler(CommandHandler("start", h.start))
    app.add_handler(CommandHandler("upgrade", h.upgrade))
    app.add_handler(CommandHandler("stats", h.stats))
    app.add_handler(CallbackQueryHandler(h.handle_callback, pattern="^(lang|plan|pay)_"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, h.handle_text))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO | filters.VIDEO | filters.Document.ALL, h.handle_media))
    if app.job_queue is not None:
        app.job_queue.run_repeating(h.send_backup, interval=BACKUP_INTERVAL_S, first=60)
    return app


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    settings = Settings.from_env()
    print(f"Bot is starting (backend: {settings.backend})...")
    build_application(settings).run_polling()


if __name__ == "__main__":
    main()
