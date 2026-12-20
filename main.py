import os
import logging
import math
from threading import Thread
from datetime import datetime

from flask import Flask
from supabase import create_client
from telegram import (
    Update,
    ReplyKeyboardMarkup,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# -------------------- НАСТРОЙКИ --------------------

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

# Существующий ID администратора оставлен без изменений.
ADMIN_ID = 1240282549

# Одна валюта на каждую поездку, без конвертации.
TRIP_CURRENCIES = {
    "🇲🇩 MDL": "MDL",
    "🇺🇸 USD": "USD",
    "🇪🇺 EUR": "EUR",
    "🇷🇴 RON": "RON",
}
TRIP_CURRENCY_STEP = 8
TRIP_PRICE_STEP = 9
TRIP_SEATS_STEP = 10
TRIP_PHOTO_STEP = 11

db = create_client(SUPABASE_URL, SUPABASE_KEY)

web = Flask(__name__)


# -------------------- RENDER --------------------

@web.route("/")
def home():
    return "PILIGRIM MD Bot is running!", 200


@web.route("/health")
def health():
    return "OK", 200


def run_web():
    web.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000)),
        use_reloader=False,
    )


# -------------------- МЕНЮ --------------------

def user_menu(lang="ru"):
    if lang == "ro":
        buttons = [
            ["🌍 Excursii", "🇷🇺 Русский"],
            ["📞 Contacte", "🔐 Administrator"],
            ["🌐 Rețele sociale"],
        ]
    else:
        buttons = [
            ["🌍 Поездки", "🇷🇴 Română"],
            ["📞 Контакты", "🔐 Администратор"],
            ["🌐 Наши социальные сети"],
        ]

    return ReplyKeyboardMarkup(
        buttons,
        resize_keyboard=True,
        is_persistent=True,
    )


def admin_menu():
    return ReplyKeyboardMarkup(
        [
            ["➕ Добавить поездку", "📋 Мои поездки"],
            ["🌍 Каталог", "❌ Отмена"],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def currency_menu():
    labels = list(TRIP_CURRENCIES)
    return ReplyKeyboardMarkup(
        [labels[:2], labels[2:], ["❌ Отмена"]],
        resize_keyboard=True,
        is_persistent=True,
    )


def social_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📘 Facebook",
                url="https://www.facebook.com/profile.php?id=100094503260340",
            )
        ],
        [
            InlineKeyboardButton(
                "📸 Instagram",
                url="https://www.instagram.com/ekskursiipiligrimmoldova/",
            )
        ],
        [
            InlineKeyboardButton(
                "📱 Viber",
                url="https://clck.ru/3Dfbyr",
            )
        ],
        [
            InlineKeyboardButton(
                "✈️ Telegram",
                url="https://t.me/piligrimexcursii",
            )
        ],
    ])


def call_menu(lang="ru"):
    """Показывает контакт компании; звонок запускается из карточки контакта."""
    label = "📞 Sunați la PILIGRIM MD" if lang == "ro" else "📞 Позвонить в PILIGRIM MD"
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(label, callback_data="show_company_contact")
    ]])


async def show_company_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await context.bot.send_contact(
        chat_id=query.message.chat_id,
        phone_number="+373062110100",
        first_name="PILIGRIM MD",
    )


# -------------------- СТАРТ --------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["lang"] = "ru"

    await update.message.reply_text(
        "Добро пожаловать в PILIGRIM MD! ✈️\n\n"
        "Путешествия, экскурсии и незабываемые впечатления!",
        reply_markup=user_menu("ru"),
    )
    await update.message.reply_text(
        "Свяжитесь с нами одним нажатием:",
        reply_markup=call_menu("ru"),
    )


# -------------------- ЯЗЫК --------------------

async def change_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message.text

    if msg == "🇷🇴 Română":
        context.user_data["lang"] = "ro"
        await update.message.reply_text(
            "Bine ați venit la PILIGRIM MD! ✈️",
            reply_markup=user_menu("ro"),
        )

    elif msg == "🇷🇺 Русский":
        context.user_data["lang"] = "ru"
        await update.message.reply_text(
            "Добро пожаловать в PILIGRIM MD! ✈️",
            reply_markup=user_menu("ru"),
        )


# -------------------- ДОБАВЛЕНИЕ ПОЕЗДКИ --------------------

def start_add_trip(context):
    context.user_data["adding_trip"] = True
    context.user_data["trip_data"] = {}
    context.user_data["trip_step"] = 0


async def ask_trip_question(update, context):
    questions = [
        "Введите название поездки на русском:",
        "Введите название поездки на румынском:",
        "Введите описание поездки на русском:",
        "Введите описание поездки на румынском:",
        "Введите страну:",
        "Введите маршрут:",
        "Введите дату поездки в формате ГГГГ-ММ-ДД:",
        "Введите время отправления в формате ЧЧ:ММ:",
        "💰 Выберите валюту поездки:",
        "Введите цену:",
        "Введите количество свободных мест:",
        "Отправьте фотографию поездки или напишите «Пропустить».",
    ]

    step = context.user_data["trip_step"]
    if step == TRIP_CURRENCY_STEP:
        await update.message.reply_text(
            questions[step],
            reply_markup=currency_menu(),
        )
    elif step == TRIP_PRICE_STEP:
        currency = context.user_data["trip_data"]["currency"]
        await update.message.reply_text(
            f"Введите цену поездки в {currency} (только сумму):",
            reply_markup=admin_menu(),
        )
    else:
        await update.message.reply_text(questions[step])


async def save_trip(update, context):
    data = context.user_data["trip_data"]

    trip = {
        "title_ru": data["title_ru"],
        "title_ro": data["title_ro"],
        "description_ru": data["description_ru"],
        "description_ro": data["description_ro"],
        "country": data["country"],
        "route": data["route"],
        "departure_date": data["departure_date"],
        "departure_time": data["departure_time"],
        "price": data["price"],
        "currency": data["currency"],
        "available_seats": data["available_seats"],
        "photo_urls": data.get("photo_urls", []),
        "is_published": True,
    }

    try:
        db.table("trips").insert(trip).execute()

        context.user_data.pop("adding_trip", None)
        context.user_data.pop("trip_data", None)
        context.user_data.pop("trip_step", None)

        await update.message.reply_text(
            "✅ Поездка успешно добавлена и опубликована!",
            reply_markup=admin_menu(),
        )

    except Exception:
        logger.exception("Ошибка сохранения поездки")
        await update.message.reply_text(
            "❌ Не удалось сохранить поездку.\n"
            "Проверьте подключение к Supabase и права доступа.",
            reply_markup=admin_menu(),
        )


# -------------------- ФОТОГРАФИЯ ПОЕЗДКИ --------------------

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("adding_trip"):
        return

    if update.effective_user.id != ADMIN_ID:
        return

    step = context.user_data.get("trip_step")

    if step != TRIP_PHOTO_STEP:
        return

    photo = update.message.photo[-1]
    context.user_data["trip_data"]["photo_urls"] = [photo.file_id]

    await save_trip(update, context)


# -------------------- СПИСОК ПОЕЗДОК --------------------

async def show_trips(update, context, admin=False):
    try:
        query = db.table("trips").select("*")

        if not admin:
            query = query.eq("is_published", True)

        result = query.order("departure_date").execute()
        trips = result.data or []

        if not trips:
            await update.message.reply_text("Пока поездок нет.")
            return

        for trip in trips:
            title = trip.get("title_ru") or "Поездка"
            country = trip.get("country") or ""
            route = trip.get("route") or ""
            date = trip.get("departure_date") or ""
            price = trip.get("price", "")
            currency = trip.get("currency") or "MDL"
            seats = trip.get("available_seats", 0)

            text = (
                f"✈️ {title}\n"
                f"🌍 Страна: {country}\n"
                f"🗺 Маршрут: {route}\n"
                f"📅 Дата: {date}\n"
                f"💰 Цена: {price} {currency}\n"
                f"👥 Свободных мест: {seats}"
            )

            photo_ids = trip.get("photo_urls") or []

            if photo_ids:
                try:
                    await update.message.reply_photo(
                        photo=photo_ids[0],
                        caption=text,
                    )
                except Exception:
                    await update.message.reply_text(text)
            else:
                await update.message.reply_text(text)

    except Exception:
        logger.exception("Ошибка загрузки поездок")
        await update.message.reply_text(
            "Не удалось загрузить поездки. Проверьте подключение к базе данных."
        )


# -------------------- ОБРАБОТКА ТЕКСТА --------------------

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message.text.strip()
    user_id = update.effective_user.id

    logger.info(
        "ADMIN CHECK: user_id=%s ADMIN_ID=%s",
        user_id,
        ADMIN_ID,
    )

    if msg == "❌ Отмена":
        context.user_data.pop("adding_trip", None)
        context.user_data.pop("trip_data", None)
        context.user_data.pop("trip_step", None)

        await update.message.reply_text(
            "Действие отменено.",
            reply_markup=admin_menu() if user_id == ADMIN_ID else user_menu(
                context.user_data.get("lang", "ru")
            ),
        )
        return

    # Язык
    if msg in ("🇷🇴 Română", "🇷🇺 Русский"):
        await change_language(update, context)
        return

    # Социальные сети
    if msg in ("🌐 Наши социальные сети", "🌐 Rețele sociale"):
        lang = context.user_data.get("lang", "ru")

        if lang == "ro":
            social_text = (
                "🌍 Urmăriți călătoriile PILIGRIM MD!\n\n"
                "Noutăți, fotografii, excursii și oferte speciale.\n"
                "Vă așteptăm pe paginile noastre:"
            )
        else:
            social_text = (
                "🌍 Следите за путешествиями PILIGRIM MD!\n\n"
                "Новости, фотографии, экскурсии и специальные предложения.\n"
                "Присоединяйтесь к нам в социальных сетях:"
            )

        await update.message.reply_text(
            social_text,
            reply_markup=social_menu(),
        )
        return

    # Администратор
    if msg in ("🔐 Администратор", "🔐 Administrator", "/admin"):
        if user_id == ADMIN_ID:
            await update.message.reply_text(
                "Панель администратора PILIGRIM MD",
                reply_markup=admin_menu(),
            )
        else:
            await update.message.reply_text("Доступ запрещён.")
        return

    # Добавление поездки
    if msg == "➕ Добавить поездку":
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return

        start_add_trip(context)
        await ask_trip_question(update, context)
        return

    # Мои поездки
    if msg == "📋 Мои поездки":
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return

        await show_trips(update, context, admin=True)
        return

    # Каталог
    if msg in ("🌍 Каталог", "🌍 Поездки", "🌍 Excursii"):
        await show_trips(
            update,
            context,
            admin=(user_id == ADMIN_ID and msg == "🌍 Каталог"),
        )
        return

    # Контакты
    if msg in ("📞 Контакты", "📞 Contacte"):
        lang = context.user_data.get("lang", "ru")
        if lang == "ro":
            contact_text = (
                "📞 PILIGRIM MD\n"
                "Pentru excursii și rezervări, contactați-ne apăsând butonul de mai jos."
            )
        else:
            contact_text = (
                "📞 PILIGRIM MD\n"
                "По вопросам поездок и бронирования нажмите кнопку ниже, чтобы позвонить нам."
            )
        await update.message.reply_text(
            contact_text,
            reply_markup=call_menu(lang),
        )
        return

    # Заполнение формы поездки
    if context.user_data.get("adding_trip"):
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return

        step = context.user_data["trip_step"]
        data = context.user_data["trip_data"]

        fields = [
            "title_ru",
            "title_ro",
            "description_ru",
            "description_ro",
            "country",
            "route",
            "departure_date",
            "departure_time",
            "currency",
            "price",
            "available_seats",
        ]

        if step == TRIP_CURRENCY_STEP:
            currency = TRIP_CURRENCIES.get(msg, msg.upper())
            if currency not in TRIP_CURRENCIES.values():
                await update.message.reply_text(
                    "Пожалуйста, выберите MDL, USD, EUR или RON.",
                    reply_markup=currency_menu(),
                )
                return

            data["currency"] = currency
            context.user_data["trip_step"] += 1
            await ask_trip_question(update, context)
            return

        if step == TRIP_PHOTO_STEP:
            if msg.lower() in ("пропустить", "skip", "пропустить фото"):
                data["photo_urls"] = []
                await save_trip(update, context)
            else:
                await update.message.reply_text(
                    "Пожалуйста, отправьте фотографию или напишите «Пропустить»."
                )
            return

        try:
            if step == 6:
                datetime.strptime(msg, "%Y-%m-%d")
            elif step == 7:
                datetime.strptime(msg, "%H:%M")
            elif step == TRIP_PRICE_STEP:
                price = float(msg.replace(",", "."))
                if not math.isfinite(price) or price < 0:
                    raise ValueError()
            elif step == TRIP_SEATS_STEP:
                if int(msg) < 0:
                    raise ValueError()

            field = fields[step]

            if step == TRIP_PRICE_STEP:
                data[field] = price
            elif step == TRIP_SEATS_STEP:
                data[field] = int(msg)
            else:
                data[field] = msg

            context.user_data["trip_step"] += 1
            await ask_trip_question(update, context)

        except ValueError:
            await update.message.reply_text(
                "Неверный формат. Попробуйте ещё раз."
            )

        return

    await update.message.reply_text(
        "Выберите нужный пункт меню.",
        reply_markup=user_menu(context.user_data.get("lang", "ru")),
    )


# -------------------- ЗАПУСК БОТА --------------------

def main():
    Thread(target=run_web, daemon=True).start()

    application = Application.builder().token(TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(show_company_contact, pattern="^show_company_contact$"))
    application.add_handler(CommandHandler("admin", handle_text))

    application.add_handler(
        MessageHandler(filters.PHOTO, handle_photo)
    )

    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )

    logger.info("PILIGRIM MD bot is starting...")

    application.run_polling(
        drop_pending_updates=True,
        allowed_updates=Update.ALL_TYPES,
    )


if __name__ == "__main__":
    main()
