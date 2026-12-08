"""User-facing texts in English and Persian."""
from __future__ import annotations

TEXTS = {
    "en": {
        "btn_plans": "💳 Plans", "btn_lang": "🌐 Change Language",
        "btn_sub": "👤 Current Subscription", "btn_help": "ℹ️ Instructions",
        "welcome": "Welcome! Please choose your language / لطفاً زبان خود را انتخاب کنید:",
        "intro": "Welcome! Send me a voice message, audio file or video and I will turn it into text. "
                 "Use the menu below for plans and settings.",
        "lang_updated": "Language updated successfully!",
        "choose_lang": "Please choose your language:",
        "plans_desc": "Select a plan to subscribe:",
        "choose_payment": "Select your payment method:",
        "pay_card": "💳 Card to Card", "pay_crypto": "🪙 Cryptocurrency (USDT)",
        "card_instructions": "💳 Card payment\n\nCard number: {card}\n\nTransfer the plan amount, then send the receipt "
                             "together with your user ID to {admin}. Your account is activated after it is verified.\n\n"
                             "Your ID: {user_id}",
        "crypto_instructions": "🪙 Crypto payment (USDT, TRC20)\n\nWallet address: {wallet}\n\nTransfer the plan amount, then "
                               "send the transaction ID or receipt together with your user ID to {admin}.\n\nYour ID: {user_id}",
        "paywall": "❌ You have used all your free transcriptions. Please choose a plan to continue.",
        "processing": "Processing your file ⏳",
        "result": "✅ Transcription result:\n\n",
        "too_large": "❌ File too large. Maximum allowed size is {mb} MB.",
        "no_speech": "No speech detected in this file. You were not charged.",
        "error": "❌ Error while processing the file. You were not charged; please try again later.",
        "status_free": "📊 Your subscription\n\nStatus: Free tier\nRemaining free files: {credits}",
        "status_premium": "📊 Your subscription\n\nStatus: Premium 🌟\nValid until: {expiry}",
        "help_text": "Send me a voice message, audio file or video (up to {mb} MB), and I will transcribe it for you.",
        "upgraded": "🎉 Your payment was verified!\nYour account is Premium for {months} month(s).\n"
                    "📅 Valid until: {expiry}\n\nYou can now use the bot without limits.",
        "no_payment_info": "Payment details are not configured yet. Please contact the administrator.",
    },
    "fa": {
        "btn_plans": "💳 طرح‌ها", "btn_lang": "🌐 تغییر زبان",
        "btn_sub": "👤 اشتراک فعلی", "btn_help": "ℹ️ راهنما",
        "welcome": "Welcome! Please choose your language / لطفاً زبان خود را انتخاب کنید:",
        "intro": "خوش آمدید! یک پیام صوتی، فایل صوتی یا ویدیو بفرستید تا آن را به متن تبدیل کنم. "
                 "از منوی زیر برای طرح‌ها و تنظیمات استفاده کنید.",
        "lang_updated": "زبان با موفقیت تغییر یافت!",
        "choose_lang": "لطفاً زبان خود را انتخاب کنید:",
        "plans_desc": "یک طرح را برای اشتراک انتخاب کنید:",
        "choose_payment": "روش پرداخت خود را انتخاب کنید:",
        "pay_card": "💳 کارت به کارت", "pay_crypto": "🪙 ارز دیجیتال (تتر)",
        "card_instructions": "💳 پرداخت کارت به کارت\n\nشماره کارت: {card}\n\nمبلغ طرح را واریز کنید و رسید را همراه با "
                             "آیدی عددی زیر برای {admin} بفرستید. پس از تأیید، حساب شما فعال می‌شود.\n\nآیدی شما: {user_id}",
        "crypto_instructions": "🪙 پرداخت با ارز دیجیتال (تتر، TRC20)\n\nآدرس کیف پول: {wallet}\n\nمبلغ طرح را واریز کنید و "
                               "شناسه تراکنش یا رسید را همراه با آیدی عددی زیر برای {admin} بفرستید.\n\nآیدی شما: {user_id}",
        "paywall": "❌ اعتبار رایگان شما به پایان رسیده است. برای ادامه لطفاً یک طرح انتخاب کنید.",
        "processing": "در حال پردازش فایل شما ⏳",
        "result": "✅ متن استخراج شده:\n\n",
        "too_large": "❌ حجم فایل بیش از حد مجاز است (حداکثر {mb} مگابایت).",
        "no_speech": "در این فایل گفتاری شناسایی نشد. اعتبار شما کسر نشد.",
        "error": "❌ خطا در پردازش فایل. اعتبار شما کسر نشد؛ لطفاً بعداً دوباره تلاش کنید.",
        "status_free": "📊 وضعیت اشتراک شما\n\nوضعیت: رایگان\nفایل‌های رایگان باقیمانده: {credits}",
        "status_premium": "📊 وضعیت اشتراک شما\n\nوضعیت: پریمیوم 🌟\nمعتبر تا: {expiry}",
        "help_text": "یک پیام صوتی، فایل صوتی یا ویدیو (حداکثر {mb} مگابایت) بفرستید تا آن را به متن تبدیل کنم.",
        "upgraded": "🎉 پرداخت شما تأیید شد!\nحساب شما به مدت {months} ماه پریمیوم شد.\n"
                    "📅 معتبر تا: {expiry}\n\nاکنون می‌توانید بدون محدودیت از ربات استفاده کنید.",
        "no_payment_info": "اطلاعات پرداخت هنوز تنظیم نشده است. لطفاً با مدیر تماس بگیرید.",
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    """Text for a language, falling back to English; ``{placeholders}`` are filled from kwargs."""
    text = TEXTS.get(lang, TEXTS["en"]).get(key) or TEXTS["en"][key]
    return text.format(**kwargs) if kwargs else text


def menu_labels(key: str) -> list[str]:
    """The same menu button in every language (used to recognise a pressed button)."""
    return [TEXTS[lang][key] for lang in TEXTS]
