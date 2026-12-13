
import os
import asyncio
import logging
from threading import Thread
from flask import Flask
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 1249282549

web = Flask(__name__)

@web.route("/")
def home():
    return "PILIGRIM MD Bot is running!"

@web.route("/health")
def health():
    return "OK", 200

def run_web():
    web.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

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
        "Добро пожаловать в PILIGRIM MD! ✈️",
        reply_markup=menu("ru")
    )

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    msg = update.message.text
    logging.info("ADMIN CHECK: user_id=%s, ADMIN_ID=%s", user_id, ADMIN_ID)
    lang = context.user_data.get("lang", "ru")

    if msg == "🇷🇴 Română":
        lang = "ro"
        context.user_data["lang"] = lang
        await update.message.reply_text(
            "Bun venit la PILIGRIM MD! ✈️",
            reply_markup=menu("ro")
        )
    elif msg == "🇷🇺 Русский":
        lang = "ru"
        context.user_data["lang"] = lang
        await update.message.reply_text(
            "Добро пожаловать в PILIGRIM MD! ✈️",
            reply_markup=menu("ru")
        )
    elif msg in ("🌍 Поездки", "🌍 Excursii"):
        answer = (
            "Catalogul excursiilor este în curs de pregătire."
            if lang == "ro" else
            "Каталог поездок пока наполняется. Скоро здесь появятся маршруты по Молдове, Румынии, Приднестровью и Украине."
        )
        await update.message.reply_text(answer)
    elif msg in ("📝 Бронирование", "📝 Rezervare"):
        answer = (
            "Scrieți ce excursie doriți să rezervați."
            if lang == "ro" else
            "Напишите, какую поездку хотите заказать. Менеджер свяжется с вами."
        )
        await update.message.reply_text(answer)
    elif msg in ("📞 Контакты", "📞 Contact"):
        answer = (
            "Contactați managerul PILIGRIM MD."
            if lang == "ro" else
            "Свяжитесь с менеджером PILIGRIM MD."
        )
        await update.message.reply_text(answer)
    elif msg == "🔐 Администратор":
        if user_id == ADMIN_ID:
            await update.message.reply_text(
                "Панель администратора PILIGRIM MD. Добро пожаловать!"
            )
        else:
            await update.message.reply_text("Доступ запрещён.")
    else:
        if user_id == ADMIN_ID:
            await update.message.reply_text("Сообщение получено.")
        else:
            await update.message.reply_text(
                "Спасибо! Ваша заявка получена. Менеджер свяжется с вами."
            )

async def run_bot():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle)
    )

    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    try:
        await asyncio.Event().wait()
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

async def main():
    await run_bot()

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()
    asyncio.run(main())
