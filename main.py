
import os
import logging
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 1249282549

logging.basicConfig(level=logging.INFO)

TEXTS = {
    "ru": {
        "welcome": "Добро пожаловать в PILIGRIM MD! ✈️",
        "trips": "Наш каталог поездок пока наполняется. Скоро здесь появятся маршруты по Молдове, Румынии, Приднестровью и Украине.",
        "book": "Напишите, какую поездку вы хотите заказать, и менеджер свяжется с вами.",
        "contact": "Свяжитесь с менеджером PILIGRIM MD."
    },
    "ro": {
        "welcome": "Bun venit la PILIGRIM MD! ✈️",
        "trips": "Catalogul excursiilor este în curs de pregătire. În curând vor apărea trasee prin Moldova, România, Transnistria și Ucraina.",
        "book": "Scrieți ce excursie doriți să rezervați, iar managerul vă va contacta.",
        "contact": "Contactați managerul PILIGRIM MD."
    }
}

def menu(lang):
    if lang == "ro":
        return ReplyKeyboardMarkup(
            [["🌍 Excursii", "📝 Rezervare"],
             ["📞 Contact", "🇷🇺 Русский"]],
            resize_keyboard=True
        )
    return ReplyKeyboardMarkup(
        [["🌍 Поездки", "📝 Бронирование"],
         ["📞 Контакты", "🇷🇴 Română"],
         ["🔐 Администратор"]],
        resize_keyboard=True
    )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["lang"] = "ru"
    await update.message.reply_text(
        TEXTS["ru"]["welcome"], reply_markup=menu("ru")
    )

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    msg = update.message.text
    lang = context.user_data.get("lang", "ru")

    if msg == "🇷🇴 Română":
        lang = "ro"
        context.user_data["lang"] = lang
        await update.message.reply_text(
            TEXTS["ro"]["welcome"], reply_markup=menu("ro")
        )
    elif msg == "🇷🇺 Русский":
        lang = "ru"
        context.user_data["lang"] = lang
        await update.message.reply_text(
            TEXTS["ru"]["welcome"], reply_markup=menu("ru")
        )
    elif msg in ("🌍 Поездки", "🌍 Excursii"):
        await update.message.reply_text(TEXTS[lang]["trips"])
    elif msg in ("📝 Бронирование", "📝 Rezervare"):
        await update.message.reply_text(TEXTS[lang]["book"])
    elif msg in ("📞 Контакты", "📞 Contact"):
        await update.message.reply_text(TEXTS[lang]["contact"])
    elif msg == "🔐 Администратор":
        if user_id == ADMIN_ID:
            await update.message.reply_text(
                "Панель администратора PILIGRIM MD доступна. "
                "Следующий этап — управление поездками и заявками."
            )
        else:
            await update.message.reply_text("Доступ запрещён.")
    else:
        if user_id == ADMIN_ID:
            await update.message.reply_text(
                "Сообщение получено. Администратор может обработать его."
            )
        else:
            await update.message.reply_text(
                "Спасибо! Ваша заявка получена. Менеджер свяжется с вами."
            )

def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в настройках сервера")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))
    app.run_polling()

if __name__ == "__main__":
    main()
