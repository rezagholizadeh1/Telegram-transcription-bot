"""Telegram handlers. They only translate between Telegram and the business logic in ``service``/``store``."""
from __future__ import annotations

import asyncio
import re
import tempfile
from datetime import datetime
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .billing import PLAN_MONTHS, plan_label
from .config import Settings
from .i18n import menu_labels, t
from .service import TranscriptionService
from .store import UserStore

MESSAGE_LIMIT = 4000  # Telegram allows 4096 characters per message


def extract_media(message) -> tuple[str, str, int] | None:
    """(file_id, extension, size_in_bytes) for the first audio/video/document attachment, or None."""
    if message.voice:
        m, ext = message.voice, "ogg"
    elif message.audio:
        m, ext = message.audio, "mp3"
    elif message.video:
        m, ext = message.video, "mp4"
    elif message.document:
        m = message.document
        name = m.file_name or ""
        ext = name.rsplit(".", 1)[-1] if "." in name else "dat"
    else:
        return None
    ext = re.sub(r"[^a-z0-9]", "", ext.lower())[:5] or "dat"
    return m.file_id, ext, m.file_size or 0


def main_menu(lang: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup([[t(lang, "btn_plans"), t(lang, "btn_sub")],
                                [t(lang, "btn_help"), t(lang, "btn_lang")]], resize_keyboard=True)


def language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("English 🇺🇸", callback_data="lang_en")],
                                 [InlineKeyboardButton("فارسی 🇮🇷", callback_data="lang_fa")]])


class BotHandlers:
    def __init__(self, settings: Settings, store: UserStore, service: TranscriptionService):
        self.settings, self.store, self.service = settings, store, service

    def _lang(self, user_id: int) -> str:
        user = self.store.get_user(user_id)
        return (user or {}).get("lang", "en")

    # ------------------------------------------------------------ commands
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        u = update.effective_user
        self.store.add_user_if_not_exists(u.id, u.username, u.first_name)
        await update.message.reply_text(t("en", "welcome"), reply_markup=language_keyboard())

    async def upgrade(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Admin only: /upgrade <user_id> <months> after a payment has been verified by hand."""
        if update.effective_user.id != self.settings.admin_id:
            return
        try:
            target, months = int(context.args[0]), int(context.args[1])
            if months < 1:
                raise ValueError
        except (IndexError, ValueError):
            await update.message.reply_text("Usage: /upgrade <user_id> <months>   e.g. /upgrade 123456789 3")
            return
        try:
            expiry = self.store.grant_premium(target, months)
        except KeyError:
            await update.message.reply_text("That user has never started the bot.")
            return
        stamp = expiry.strftime("%Y-%m-%d %H:%M")
        await update.message.reply_text(f"✅ User {target} upgraded for {months} month(s). Expires {stamp}.")
        await context.bot.send_message(chat_id=target, text=t(self._lang(target), "upgraded", months=months, expiry=stamp))

    async def stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Admin only: the free-to-paid funnel at a glance."""
        if update.effective_user.id != self.settings.admin_id:
            return
        s = self.store.funnel_stats()
        await update.message.reply_text("\n".join(f"{k.replace('_', ' ')}: {v}" for k, v in s.items()))

    # ---------------------------------------------------------------- menu
    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text, uid = update.message.text, update.effective_user.id
        user = self.store.get_user(uid)
        if not user:
            return
        lang = user["lang"] or "en"
        if text in menu_labels("btn_lang"):
            await update.message.reply_text(t(lang, "choose_lang"), reply_markup=language_keyboard())
        elif text in menu_labels("btn_plans"):
            kb = [[InlineKeyboardButton(plan_label(lang, m), callback_data=f"plan_{m}")] for m in PLAN_MONTHS]
            await update.message.reply_text(t(lang, "plans_desc"), reply_markup=InlineKeyboardMarkup(kb))
        elif text in menu_labels("btn_sub"):
            if self.store.is_premium_active(uid):
                expiry = self.store.get_user(uid)["expire_date"]
                await update.message.reply_text(t(lang, "status_premium", expiry=expiry))
            else:
                await update.message.reply_text(t(lang, "status_free", credits=user["free_credits"]))
        elif text in menu_labels("btn_help"):
            await update.message.reply_text(t(lang, "help_text", mb=self.settings.max_file_mb))

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        u = update.effective_user
        self.store.add_user_if_not_exists(u.id, u.username, u.first_name)
        user = self.store.get_user(u.id)
        lang, data = user["lang"] or "en", q.data

        if data.startswith("lang_"):
            new = data.split("_")[1]
            self.store.set_field(u.id, "lang", new)
            first_time = not user["seen_intro"]
            self.store.set_field(u.id, "seen_intro", 1)
            await q.message.delete()
            await context.bot.send_message(chat_id=u.id, text=t(new, "intro" if first_time else "lang_updated"),
                                           reply_markup=main_menu(new))
        elif data.startswith("plan_"):
            months = data.split("_")[1]
            kb = [[InlineKeyboardButton(t(lang, "pay_card"), callback_data=f"pay_card_{months}")],
                  [InlineKeyboardButton(t(lang, "pay_crypto"), callback_data=f"pay_crypto_{months}")]]
            await q.edit_message_text(t(lang, "choose_payment"), reply_markup=InlineKeyboardMarkup(kb))
        elif data.startswith("pay_"):
            _, method, months = data.split("_")
            self.store.set_field(u.id, "pending_plan", months)
            s = self.settings
            if method == "card" and s.card_number and s.admin_username:
                msg = t(lang, "card_instructions", card=s.card_number, admin=s.admin_username, user_id=u.id)
            elif method == "crypto" and s.usdt_address and s.admin_username:
                msg = t(lang, "crypto_instructions", wallet=s.usdt_address, admin=s.admin_username, user_id=u.id)
            else:
                msg = t(lang, "no_payment_info")
            await q.edit_message_text(msg)

    # --------------------------------------------------------------- media
    async def handle_media(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        user = self.store.get_user(uid)
        if not user:
            u = update.effective_user
            self.store.add_user_if_not_exists(u.id, u.username, u.first_name)
            user = self.store.get_user(uid)
        lang = user["lang"] or "en"
        media = extract_media(update.message)
        if media is None:
            return
        file_id, ext, size = media
        mb = self.settings.max_file_mb

        if size > self.settings.max_file_bytes:
            await update.message.reply_text(t(lang, "too_large", mb=mb))
            return

        status = await update.message.reply_text(t(lang, "processing"))
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / f"input.{ext}")
            try:
                tg_file = await context.bot.get_file(file_id)
                await tg_file.download_to_drive(path)
                loop = asyncio.get_running_loop()
                outcome = await loop.run_in_executor(None, self.service.process, uid, path, lang, size)
            except Exception as exc:  # download problems etc.
                print(f"media handling error for user {uid}: {exc}")
                await status.edit_text(t(lang, "error"))
                return

        if outcome.status == "ok":
            body = t(lang, "result") + outcome.text
            if len(body) <= MESSAGE_LIMIT:
                await status.edit_text(body)
            else:
                await status.edit_text(t(lang, "result").strip() + " 📎")
                await update.message.reply_document(document=outcome.text.encode("utf-8"), filename="transcription.txt")
        else:
            key = {"paywall": "paywall", "too_large": "too_large", "no_speech": "no_speech"}.get(outcome.status, "error")
            await status.edit_text(t(lang, key, mb=mb))

    # ------------------------------------------------------------- backups
    async def send_backup(self, context: ContextTypes.DEFAULT_TYPE):
        """Scheduled job: send the user table to the admin as CSV (it holds personal data; keep it private)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "users_backup.csv")
            try:
                n = self.store.export_users_csv(path)
                stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with open(path, "rb") as f:
                    await context.bot.send_document(chat_id=self.settings.admin_id, document=f,
                                                    caption=f"📊 Automated backup\n⏱ {stamp}\n👥 Users: {n}")
            except Exception as exc:
                await context.bot.send_message(chat_id=self.settings.admin_id, text=f"⚠️ Backup failed: {exc}")
