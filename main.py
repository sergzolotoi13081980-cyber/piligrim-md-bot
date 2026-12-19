import os
import logging
from threading import Thread
from datetime import datetime, timezone

from flask import Flask
from supabase import create_client
from telegram import (
    Update, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
ADMIN_ID = 1240282549  # Существующий ID администратора не изменён.
MAX_MEDIA = 10

db = create_client(SUPABASE_URL, SUPABASE_KEY)
web = Flask(__name__)

@web.route("/")
def home():
    return "PILIGRIM MD Bot is running!", 200

@web.route("/health")
def health():
    return "OK", 200

def run_web():
    web.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)), use_reloader=False)

# -------------------- МЕНЮ --------------------
def user_menu(lang="ru"):
    if lang == "ro":
        buttons = [
            ["🌍 Excursii", "🇷🇺 Русский"],
            ["📞 Contacte", "🔐 Administrator"],
            ["🌐 Rețele sociale"],
            ["📸 Foto și video de la turiști"],
            ["🏆 Galeria turiștilor"],
            ["⭐ Evaluați PILIGRIM MD"],
        ]
    else:
        buttons = [
            ["🌍 Поездки", "🇷🇴 Română"],
            ["📞 Контакты", "🔐 Администратор"],
            ["🌐 Наши социальные сети"],
            ["📸 Фото и видео туристов"],
            ["🏆 Галерея туристов"],
            ["⭐ Оценить PILIGRIM MD"],
        ]
    return ReplyKeyboardMarkup(buttons, resize_keyboard=True, is_persistent=True)

def admin_menu():
    return ReplyKeyboardMarkup([
        ["➕ Добавить поездку", "📋 Мои поездки"],
        ["🌍 Каталог", "❌ Отмена"],
    ], resize_keyboard=True, is_persistent=True)

def social_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📘 Facebook", url="https://www.facebook.com/profile.php?id=100094503260340")],
        [InlineKeyboardButton("📸 Instagram", url="https://www.instagram.com/ekskursiipiligrimmoldova/")],
        [InlineKeyboardButton("📱 Viber", url="https://clck.ru/3Dfbyr")],
        [InlineKeyboardButton("✈️ Telegram", url="https://t.me/piligrimexcursii")],
    ])

def call_menu(lang="ru"):
    label = "📞 Sunați la PILIGRIM MD" if lang == "ro" else "📞 Позвонить в PILIGRIM MD"
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data="show_company_contact")]])

async def show_company_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await context.bot.send_contact(chat_id=query.message.chat_id, phone_number="+373062110100", first_name="PILIGRIM MD")

# -------------------- ОТЗЫВЫ И МАТЕРИАЛЫ ТУРИСТОВ --------------------
def finish_menu(lang="ru"):
    label = "✅ Gata" if lang == "ro" else "✅ Готово"
    cancel = "❌ Anulare" if lang == "ro" else "❌ Отмена"
    return ReplyKeyboardMarkup([[label, cancel]], resize_keyboard=True, is_persistent=True)

def rating_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"{n} ⭐", callback_data=f"rating_{n}") for n in range(1, 6)]
    ])

async def begin_media_submission(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get("lang", "ru")
    context.user_data["community_submission"] = {"kind": "gallery", "media": []}
    context.user_data["community_step"] = "media"
    prompt = ("Trimiteți fotografii sau videoclipuri din excursie. Puteți trimite până la 10 fișiere. "
              "Când terminați, apăsați «Gata»." if lang == "ro" else
              "Отправьте фотографии или видео из поездки. Можно отправить до 10 файлов. Когда закончите, нажмите «Готово».")
    await update.message.reply_text(prompt, reply_markup=finish_menu(lang))

async def begin_review(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get("lang", "ru")
    context.user_data["community_submission"] = {"kind": "review", "media": []}
    context.user_data["community_step"] = "rating"
    prompt = "Câte stele acordați PILIGRIM MD?" if lang == "ro" else "Сколько звёзд вы поставите PILIGRIM MD?"
    await update.message.reply_text(prompt, reply_markup=rating_keyboard())

async def save_community_submission(update: Update, context: ContextTypes.DEFAULT_TYPE):
    submission = context.user_data.get("community_submission")
    if not submission:
        return
    user = update.effective_user
    payload = {
        "user_id": user.id,
        "user_name": user.full_name or "",
        "username": user.username or "",
        "lang": context.user_data.get("lang", "ru"),
        "kind": submission["kind"],
        "rating": submission.get("rating"),
        "review_text": submission.get("review_text", ""),
        "media": submission.get("media", []),
        "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        result = db.table("community_submissions").insert(payload).execute()
        rows = result.data or []
        if not rows or "id" not in rows[0]:
            raise RuntimeError("Supabase did not return the submission ID")
        submission_id = rows[0]["id"]
        lang = context.user_data.get("lang", "ru")
        kind_text = "Recenzie" if submission["kind"] == "review" else "Fotografii/video de la turist"
        admin_text = (
            f"🆕 Material nou de la turist\nID: {submission_id}\nTip: {kind_text}\n"
            f"Nume: {user.full_name}\nTelegram: @{user.username or '—'}\nUser ID: {user.id}\n"
            f"Evaluare: {submission.get('rating') or '—'} ⭐\n"
            f"Recenzie: {submission.get('review_text') or '—'}\nFișiere: {len(submission.get('media', []))}"
        )
        moderation = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Одобрить / Aproba", callback_data=f"moderate_approve_{submission_id}"),
            InlineKeyboardButton("❌ Отклонить / Respinge", callback_data=f"moderate_reject_{submission_id}"),
        ]])
        await context.bot.send_message(chat_id=ADMIN_ID, text=admin_text, reply_markup=moderation)
        for item in submission.get("media", []):
            if item["type"] == "photo":
                await context.bot.send_photo(chat_id=ADMIN_ID, photo=item["file_id"])
            else:
                await context.bot.send_video(chat_id=ADMIN_ID, video=item["file_id"])
        context.user_data.pop("community_submission", None)
        context.user_data.pop("community_step", None)
        done = ("Mulțumim! Materialul a fost trimis administratorului pentru verificare." if lang == "ro" else
                "Спасибо! Материал отправлен администратору на проверку. Он не будет опубликован без одобрения.")
        await update.message.reply_text(done, reply_markup=user_menu(lang))
    except Exception:
        logger.exception("Не удалось сохранить материал/отзыв туриста")
        lang = context.user_data.get("lang", "ru")
        error = "Nu am putut trimite materialul. Încercați din nou mai târziu." if lang == "ro" else "Не удалось отправить материал. Попробуйте позже."
        await update.message.reply_text(error, reply_markup=user_menu(lang))


async def show_approved_gallery(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lang = context.user_data.get("lang", "ru")
    try:
        result = (db.table("community_submissions").select("user_name,kind,rating,review_text,media,created_at")
                  .eq("status", "approved").order("created_at", desc=True).limit(20).execute())
        entries = result.data or []
        if not entries:
            await update.message.reply_text("Galeria va fi disponibilă în curând." if lang == "ro" else "Галерея пока пуста. Одобренные материалы появятся здесь.")
            return
        await update.message.reply_text("🏆 Galeria turiștilor PILIGRIM MD" if lang == "ro" else "🏆 Галерея туристов PILIGRIM MD")
        for entry in entries:
            caption_parts = []
            if entry.get("rating"):
                caption_parts.append(f"⭐ {entry['rating']}/5")
            if entry.get("review_text"):
                caption_parts.append(entry["review_text"][:900])
            caption = "\n".join(caption_parts) or ("Fotografii/video de la turiști" if lang == "ro" else "Фото и видео туристов")
            for item in (entry.get("media") or []):
                try:
                    if item.get("type") == "photo":
                        await update.message.reply_photo(photo=item["file_id"], caption=caption[:1024])
                    elif item.get("type") == "video":
                        await update.message.reply_video(video=item["file_id"], caption=caption[:1024])
                except Exception:
                    logger.exception("Не удалось показать файл из галереи")
    except Exception:
        logger.exception("Ошибка загрузки галереи туристов")
        await update.message.reply_text("Не удалось загрузить галерею. Попробуйте позже.")

async def handle_community_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    submission = context.user_data.get("community_submission")
    if not submission or context.user_data.get("community_step") != "media":
        return
    media = submission.setdefault("media", [])
    if len(media) >= MAX_MEDIA:
        lang = context.user_data.get("lang", "ru")
        await update.message.reply_text("Limita este de 10 fișiere." if lang == "ro" else "Можно отправить не более 10 файлов.")
        return
    if update.message.photo:
        media.append({"type": "photo", "file_id": update.message.photo[-1].file_id})
    elif update.message.video:
        media.append({"type": "video", "file_id": update.message.video.file_id})
    lang = context.user_data.get("lang", "ru")
    count = len(media)
    await update.message.reply_text(
        (f"Fișier primit ({count}/{MAX_MEDIA}). Trimiteți altul sau apăsați «Gata»." if lang == "ro" else
         f"Файл получен ({count}/{MAX_MEDIA}). Отправьте следующий или нажмите «Готово».")
    )

async def handle_rating_and_moderation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    if data.startswith("rating_"):
        submission = context.user_data.get("community_submission")
        if not submission or context.user_data.get("community_step") != "rating":
            await query.answer("Сессия оценки завершена.", show_alert=True)
            return
        rating = int(data.split("_", 1)[1])
        submission["rating"] = rating
        context.user_data["community_step"] = "review_text"
        await query.answer()
        lang = context.user_data.get("lang", "ru")
        await query.message.reply_text(
            "Scrieți câteva cuvinte despre experiența dvs. sau trimiteți «Sari peste»." if lang == "ro" else
            "Напишите несколько слов о впечатлениях или отправьте «Пропустить»."
        )
        return

    if data.startswith("moderate_"):
        if query.from_user.id != ADMIN_ID:
            await query.answer("Доступ запрещён.", show_alert=True)
            return
        parts = data.split("_", 2)
        if len(parts) != 3 or parts[1] not in ("approve", "reject"):
            await query.answer("Некорректная команда.", show_alert=True)
            return
        action, submission_id = parts[1], parts[2]
        status = "approved" if action == "approve" else "rejected"
        try:
            db.table("community_submissions").update({
                "status": status,
                "moderated_at": datetime.now(timezone.utc).isoformat(),
                "moderated_by": ADMIN_ID,
            }).eq("id", int(submission_id)).eq("status", "pending").execute()
            found = db.table("community_submissions").select("user_id,lang").eq("id", int(submission_id)).limit(1).execute()
            if found.data:
                user_id = found.data[0].get("user_id")
                user_lang = found.data[0].get("lang", "ru")
                if user_id:
                    try:
                        if user_lang == "ro":
                            notice = ("Materialul dvs. a fost aprobat de echipa PILIGRIM MD. Mulțumim!" if status == "approved" else
                                      "Vă mulțumim pentru trimitere. Din păcate, materialul nu a trecut moderarea.")
                        else:
                            notice = ("Ваш материал одобрен командой PILIGRIM MD. Спасибо!" if status == "approved" else
                                      "Спасибо за отправку. К сожалению, материал не прошёл модерацию.")
                        await context.bot.send_message(chat_id=user_id, text=notice)
                    except Exception:
                        logger.info("Не удалось уведомить пользователя %s", user_id)
            await query.answer("Готово" if status == "approved" else "Отклонено")
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(f"Заявка #{submission_id}: {status}.")
        except Exception:
            logger.exception("Ошибка модерации заявки %s", submission_id)
            await query.answer("Не удалось обновить статус в Supabase.", show_alert=True)

# -------------------- СТАРТ И ЯЗЫК --------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    context.user_data["lang"] = "ru"
    await update.message.reply_text(
        "Добро пожаловать в PILIGRIM MD! ✈️\n\nПутешествия, экскурсии и незабываемые впечатления!",
        reply_markup=user_menu("ru"),
    )
    await update.message.reply_text("Свяжитесь с нами одним нажатием:", reply_markup=call_menu("ru"))

async def change_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message.text
    if msg == "🇷🇴 Română":
        context.user_data["lang"] = "ro"
        await update.message.reply_text("Bine ați venit la PILIGRIM MD! ✈️", reply_markup=user_menu("ro"))
    elif msg == "🇷🇺 Русский":
        context.user_data["lang"] = "ru"
        await update.message.reply_text("Добро пожаловать в PILIGRIM MD! ✈️", reply_markup=user_menu("ru"))

# -------------------- ДОБАВЛЕНИЕ ПОЕЗДКИ --------------------
def start_add_trip(context):
    context.user_data["adding_trip"] = True
    context.user_data["trip_data"] = {}
    context.user_data["trip_step"] = 0

async def ask_trip_question(update, context):
    questions = [
        "Введите название поездки на русском:", "Введите название поездки на румынском:",
        "Введите описание поездки на русском:", "Введите описание поездки на румынском:",
        "Введите страну:", "Введите маршрут:", "Введите дату поездки в формате ГГГГ-ММ-ДД:",
        "Введите время отправления в формате ЧЧ:ММ:", "Введите цену:",
        "Введите количество свободных мест:", "Отправьте фотографию поездки или напишите «Пропустить».",
    ]
    await update.message.reply_text(questions[context.user_data["trip_step"]])

async def save_trip(update, context):
    data = context.user_data["trip_data"]
    trip = {
        "title_ru": data["title_ru"], "title_ro": data["title_ro"],
        "description_ru": data["description_ru"], "description_ro": data["description_ro"],
        "country": data["country"], "route": data["route"],
        "departure_date": data["departure_date"], "departure_time": data["departure_time"],
        "price": data["price"], "currency": "MDL", "available_seats": data["available_seats"],
        "photo_urls": data.get("photo_urls", []), "is_published": True,
    }
    try:
        db.table("trips").insert(trip).execute()
        for key in ("adding_trip", "trip_data", "trip_step"):
            context.user_data.pop(key, None)
        await update.message.reply_text("✅ Поездка успешно добавлена и опубликована!", reply_markup=admin_menu())
    except Exception:
        logger.exception("Ошибка сохранения поездки")
        await update.message.reply_text("❌ Не удалось сохранить поездку. Проверьте подключение к Supabase и права доступа.", reply_markup=admin_menu())

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("community_step") == "media":
        await handle_community_media(update, context)
        return
    if not context.user_data.get("adding_trip") or update.effective_user.id != ADMIN_ID:
        return
    if context.user_data.get("trip_step") != 10:
        return
    context.user_data["trip_data"]["photo_urls"] = [update.message.photo[-1].file_id]
    await save_trip(update, context)

async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await handle_community_media(update, context)

# -------------------- СПИСОК ПОЕЗДОК --------------------
async def show_trips(update, context, admin=False):
    try:
        query = db.table("trips").select("*")
        if not admin:
            query = query.eq("is_published", True)
        trips = query.order("departure_date").execute().data or []
        if not trips:
            await update.message.reply_text("Пока поездок нет.")
            return
        for trip in trips:
            text_value = (
                f"✈️ {trip.get('title_ru') or 'Поездка'}\n"
                f"🌍 Страна: {trip.get('country') or ''}\n🗺 Маршрут: {trip.get('route') or ''}\n"
                f"📅 Дата: {trip.get('departure_date') or ''}\n"
                f"💰 Цена: {trip.get('price', '')} {trip.get('currency') or 'MDL'}\n"
                f"👥 Свободных мест: {trip.get('available_seats', 0)}"
            )
            photos = trip.get("photo_urls") or []
            if photos:
                try:
                    await update.message.reply_photo(photo=photos[0], caption=text_value)
                except Exception:
                    await update.message.reply_text(text_value)
            else:
                await update.message.reply_text(text_value)
    except Exception:
        logger.exception("Ошибка загрузки поездок")
        await update.message.reply_text("Не удалось загрузить поездки. Проверьте подключение к базе данных.")

# -------------------- ОБРАБОТКА ТЕКСТА --------------------
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message.text.strip()
    user_id = update.effective_user.id
    lang = context.user_data.get("lang", "ru")

    if msg in ("❌ Отмена", "❌ Anulare"):
        for key in ("adding_trip", "trip_data", "trip_step", "community_submission", "community_step"):
            context.user_data.pop(key, None)
        await update.message.reply_text("Действие отменено.", reply_markup=admin_menu() if user_id == ADMIN_ID else user_menu(lang))
        return

    if msg in ("🇷🇴 Română", "🇷🇺 Русский"):
        await change_language(update, context)
        return

    if msg in ("📸 Фото и видео туристов", "📸 Foto și video de la turiști"):
        await begin_media_submission(update, context)
        return
    if msg in ("🏆 Галерея туристов", "🏆 Galeria turiștilor"):
        await show_approved_gallery(update, context)
        return
    if msg in ("⭐ Оценить PILIGRIM MD", "⭐ Evaluați PILIGRIM MD"):
        await begin_review(update, context)
        return

    if msg in ("🌐 Наши социальные сети", "🌐 Rețele sociale"):
        social_text = (
            "🌍 Urmăriți călătoriile PILIGRIM MD!\n\nNoutăți, fotografii, excursii și oferte speciale.\nVă așteptăm pe paginile noastre:"
            if lang == "ro" else
            "🌍 Следите за путешествиями PILIGRIM MD!\n\nНовости, фотографии, экскурсии и специальные предложения.\nПрисоединяйтесь к нам в социальных сетях:"
        )
        await update.message.reply_text(social_text, reply_markup=social_menu())
        return

    if msg in ("🔐 Администратор", "🔐 Administrator", "/admin"):
        if user_id == ADMIN_ID:
            await update.message.reply_text("Панель администратора PILIGRIM MD", reply_markup=admin_menu())
        else:
            await update.message.reply_text("Доступ запрещён.")
        return

    if msg == "➕ Добавить поездку":
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return
        start_add_trip(context)
        await ask_trip_question(update, context)
        return
    if msg == "📋 Мои поездки":
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return
        await show_trips(update, context, admin=True)
        return
    if msg in ("🌍 Каталог", "🌍 Поездки", "🌍 Excursii"):
        await show_trips(update, context, admin=(user_id == ADMIN_ID and msg == "🌍 Каталог"))
        return
    if msg in ("📞 Контакты", "📞 Contacte"):
        contact_text = (
            "📞 PILIGRIM MD\nPentru excursii și rezervări, contactați-ne apăsând butonul de mai jos."
            if lang == "ro" else
            "📞 PILIGRIM MD\nПо вопросам поездок и бронирования нажмите кнопку ниже, чтобы позвонить нам."
        )
        await update.message.reply_text(contact_text, reply_markup=call_menu(lang))
        return

    if context.user_data.get("community_step") == "review_text":
        submission = context.user_data["community_submission"]
        if msg.lower() not in ("пропустить", "sari peste", "skip"):
            submission["review_text"] = msg
        context.user_data["community_step"] = "media"
        await update.message.reply_text(
            "Trimiteți fotografii/video (opțional), apoi apăsați «Gata»." if lang == "ro" else
            "Теперь можно приложить фото или видео (необязательно), затем нажмите «Готово».",
            reply_markup=finish_menu(lang),
        )
        return

    if context.user_data.get("community_step") == "media":
        if msg in ("✅ Готово", "✅ Gata"):
            if context.user_data.get("community_submission", {}).get("kind") == "gallery" and not context.user_data.get("community_submission", {}).get("media"):
                await update.message.reply_text("Сначала отправьте хотя бы один файл." if lang == "ru" else "Trimiteți cel puțin un fișier.")
                return
            await save_community_submission(update, context)
        else:
            await update.message.reply_text("Отправьте фото/видео или нажмите «Готово»." if lang == "ru" else "Trimiteți foto/video sau apăsați «Gata».")
        return

    if context.user_data.get("adding_trip"):
        if user_id != ADMIN_ID:
            await update.message.reply_text("Доступ запрещён.")
            return
        step = context.user_data["trip_step"]
        data = context.user_data["trip_data"]
        fields = ["title_ru", "title_ro", "description_ru", "description_ro", "country", "route", "departure_date", "departure_time", "price", "available_seats"]
        if step == 10:
            if msg.lower() in ("пропустить", "skip", "пропустить фото"):
                data["photo_urls"] = []
                await save_trip(update, context)
            else:
                await update.message.reply_text("Пожалуйста, отправьте фотографию или напишите «Пропустить».")
            return
        try:
            if step == 6:
                datetime.strptime(msg, "%Y-%m-%d")
            elif step == 7:
                datetime.strptime(msg, "%H:%M")
            elif step == 8:
                float(msg.replace(",", "."))
            elif step == 9 and int(msg) < 0:
                raise ValueError()
            field = fields[step]
            if step == 8:
                data[field] = float(msg.replace(",", "."))
            elif step == 9:
                data[field] = int(msg)
            else:
                data[field] = msg
            context.user_data["trip_step"] += 1
            await ask_trip_question(update, context)
        except ValueError:
            await update.message.reply_text("Неверный формат. Попробуйте ещё раз.")
        return

    await update.message.reply_text("Выберите нужный пункт меню.", reply_markup=user_menu(lang))

# -------------------- ЗАПУСК --------------------
def main():
    Thread(target=run_web, daemon=True).start()
    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(show_company_contact, pattern="^show_company_contact$"))
    application.add_handler(CallbackQueryHandler(handle_rating_and_moderation, pattern="^(rating_[1-5]|moderate_(approve|reject)_\\d+)$"))
    application.add_handler(CommandHandler("admin", handle_text))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    application.add_handler(MessageHandler(filters.VIDEO, handle_video))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    logger.info("PILIGRIM MD bot is starting...")
    application.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
