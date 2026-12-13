
import os
import asyncio
import logging
from threading import Thread

from flask import Flask
from supabase import create_client
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

logging.basicConfig(level=logging.INFO)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = 1240282549

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

db = create_client(SUPABASE_URL, SUPABASE_KEY)

web = Flask(__name__)

@web.route("/")
def home():
    return "PILIGRIM MD Bot is running!"

@web.route("/health")
def health():
    return "OK", 200

def run_web():
    web.run(host="0.0.0.0",
            port=int(os.environ.get("PORT", 10000)))

def admin_menu():
    return ReplyKeyboardMarkup(
        [
            ["➕ Добавить поездку", "📋 Мои поездки"],
            ["🌍 Каталог", "❌ Отмена"]
        ],
        resize_keyboard=True
    )

def user_menu():
    return ReplyKeyboardMarkup(
        [
            ["🌍 Поездки", "🇷🇴 Română"],
            ["📞 Контакты", "🔐 Администратор"]
        ],
        resize_keyboard=True,
        is_persistent=True
    )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["lang"] = "ru"
    await update.message.reply_text(
        "Добро пожаловать в PILIGRIM MD! ✈️",
        reply_markup=user_menu()
    )

async def show_trips(update, context):
    result = db.table("trips").select("*").eq(
        "is_published", True
    ).execute()

    trips = result.data

    if not trips:
        await update.message.reply_text("Пока поездок нет.")
        return

    for trip in trips:
        text = (
            f"🌍 {trip['title_ru']}\n\n"
            f"Описание: {trip.get('description_ru') or '—'}\n"
            f"Страна: {trip.get('country') or '—'}\n"
            f"Маршрут: {trip.get('route') or '—'}\n"
            f"Дата: {trip.get('departure_date') or '—'}\n"
            f"Время: {trip.get('departure_time') or '—'}\n"
            f"Цена: {trip.get('price') or '—'} "
            f"{trip.get('currency') or 'MDL'}\n"
            f"Свободных мест: {trip.get('available_seats') or 0}"
        )

        photos = trip.get("photo_urls") or []

        if photos:
            await update.message.reply_photo(
                photo=photos[0],
                caption=text
            )
        else:
            await update.message.reply_text(text)

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    user_id = update.effective_user.id
    msg = update.message.text or ""
    state = context.user_data.get("state")

    if msg == "❌ Отмена":
        context.user_data.clear()
        await update.message.reply_text(
            "Действие отменено.",
            reply_markup=admin_menu()
        )
        return

    if state == "photo":
        if update.message.photo:
            photo_id = update.message.photo[-1].file_id
            context.user_data["trip"]["photo_urls"] = [photo_id]
        elif msg.lower() not in ("пропустить", "skip"):
            await update.message.reply_text(
                "Отправь фотографию или напиши «Пропустить»."
            )
            return

        trip = context.user_data["trip"]

        try:
            db.table("trips").insert(trip).execute()
            context.user_data.clear()
            await update.message.reply_text(
                "✅ Поездка успешно добавлена!",
                reply_markup=admin_menu()
            )
        except Exception:
            logging.exception("Trip save failed")
            await update.message.reply_text(
                "Не удалось сохранить поездку. Проверь настройки базы данных."
            )
        return

    if state:
        trip = context.user_data["trip"]

        fields = {
            "title": ("title_ru", "Введите название поездки:"),
            "description": ("description_ru", "Введите описание поездки:"),
            "country": ("country", "Укажите страну:"),
            "route": ("route", "Укажите маршрут:"),
            "date": ("departure_date", "Введите дату в формате ГГГГ-ММ-ДД:"),
            "time": ("departure_time", "Введите время, например 08:30:"),
            "price": ("price", "Введите цену числом:"),
            "seats": ("available_seats", "Введите количество свободных мест:")
        }

        field, question = fields[state]

        try:
            if state == "price":
                trip[field] = float(msg.replace(",", "."))
            elif state == "seats":
                trip[field] = int(msg)
            else:
                trip[field] = msg
        except ValueError:
            await update.message.reply_text("Пожалуйста, введи корректное значение.")
            return

        order = [
            "title", "description", "country", "route",
            "date", "time", "price", "seats", "photo"
        ]

        next_index = order.index(state) + 1
        next_state = order[next_index]
        context.user_data["state"] = next_state

        if next_state == "photo":
            await update.message.reply_text(
                "Теперь отправь фотографию поездки.\n"
                "Или напиши «Пропустить»."
            )
        else:
            await update.message.reply_text(fields[next_state][1])
        return

    if msg == "🇷🇴 Română":
        context.user_data["lang"] = "ro"
        await update.message.reply_text(
            "Bun venit la PILIGRIM MD!",
            reply_markup=ReplyKeyboardMarkup(
                [["🌍 Excursii", "🇷🇺 Русский"]],
                resize_keyboard=True
            )
        )
        return

    if msg == "🇷🇺 Русский":
        context.user_data["lang"] = "ru"
        await update.message.reply_text(
            "Добро пожаловать в PILIGRIM MD!",
            reply_markup=user_menu()
        )
        return
logging.info("ADMIN CHECK: user_id=%s ADMIN_ID=%s", user_id, ADMIN_ID)

    if msg in ("🔐 Администратор", "/admin"):
        if user_id == ADMIN_ID:
            await update.message.reply_text(
                "🔐 Панель администратора PILIGRIM MD",
                reply_markup=admin_menu()
            )
        else:
            await update.message.reply_text("Доступ запрещён.")
        return

    if user_id == ADMIN_ID and msg == "➕ Добавить поездку":
        context.user_data["trip"] = {
            "title_ru": "",
            "description_ru": "",
            "is_published": True,
            "currency": "MDL"
        }
        context.user_data["state"] = "title"
        await update.message.reply_text("Введите название поездки:")
        return

    if user_id == ADMIN_ID and msg == "📋 Мои поездки":
        result = db.table("trips").select(
            "id,title_ru,departure_date,price"
        ).order("id", desc=True).execute()

        if not result.data:
            await update.message.reply_text("Поездок пока нет.")
        else:
            for trip in result.data:
                await update.message.reply_text(
                    f"№ {trip['id']} — {trip['title_ru']}\n"
                    f"Дата: {trip.get('departure_date')}\n"
                    f"Цена: {trip.get('price')} MDL"
                )
        return

    if msg in ("🌍 Поездки", "🌍 Каталог", "🌍 Excursii"):
        try:
            await show_trips(update, context)
        except Exception:
            logging.exception("Catalog error")
            await update.message.reply_text(
                "Не удалось загрузить каталог. Попробуйте позже."
            )
        return

    if msg == "📞 Контакты":
        await update.message.reply_text(
            "Свяжитесь с менеджером PILIGRIM MD."
        )
        return

    await update.message.reply_text(
        "Спасибо! Ваше сообщение получено."
    )

async def main():
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        MessageHandler(
            (filters.TEXT | filters.PHOTO) & ~filters.COMMAND,
            handle
        )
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

if __name__ == "__main__":
    Thread(target=run_web, daemon=True).start()
    asyncio.run(main())

