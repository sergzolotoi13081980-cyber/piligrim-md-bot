import asyncio
import concurrent.futures
import hmac
import json
from decimal import Decimal
import os
import re
import logging
import math
from pathlib import Path
from threading import Thread
from functools import partial
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request, build_opener
from urllib.error import HTTPError
from uuid import uuid4
from tourist_telegram_auth import tourist_auth_start
from staff_trip_draft import FIELDS as STAFF_TRIP_FIELDS, parse_field as parse_staff_trip, validate_trip as validate_staff_trip, summary as staff_trip_summary

from flask import Flask, request, jsonify
from flask import request as flask_request
from trip_change_delivery import run_due, NotAttempted, DefinitiveRefusal
from supabase import create_client
from telegram import (Update, ReplyKeyboardMarkup, InlineKeyboardMarkup, InlineKeyboardButton,
                      BotCommand, BotCommandScopeDefault, BotCommandScopeAllPrivateChats,
                      BotCommandScopeChat, MenuButtonDefault, MenuButtonCommands, InputFile)
from telegram.error import RetryAfter
from tourist_assistant import ASK_BUTTON, ASK_BUTTON_ALIASES, INTRO, answer as public_answer, language as question_language, TEXT as ASSIST_TEXT, contact as assistant_contact, BASE as SITE_BASE, NoRedirect, current_trips, upcoming
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

# -------------------- НАСТРОЙКИ --------------------
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
# Не записывать URL запросов Telegram с токеном в обычный лог.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
ADMIN_ID = 1240282549
MAX_MEDIA = 10
LOGO_PATH = Path(__file__).resolve().parent / "logo.png"
TRIP_CURRENCIES = {"🇲🇩 MDL": "MDL", "🇺🇸 USD": "USD", "🇪🇺 EUR": "EUR", "🇷🇴 RON": "RON"}
TRIP_CURRENCY_STEP = 8
TRIP_PRICE_STEP = 9
TRIP_SEATS_STEP = 10
TRIP_PHOTO_STEP = 11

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
def keyboard(buttons):
    return ReplyKeyboardMarkup(buttons, resize_keyboard=True, is_persistent=True)

# Keep all original routes; only the displayed labels and arrangement are shorter.
MENU_ALIASES = {
    "🔐 Админ": "🔐 Администратор",
    "🔐 Admin": "🔐 Administrator",
    "📸 Фото/видео": "📸 Фото и видео туристов",
    "📸 Foto/video": "📸 Foto și video de la turiști",
    "🏆 Галерея": "🏆 Галерея туристов",
    "🏆 Galerie": "🏆 Galeria turiștilor",
    "⭐ Оценить": "⭐ Оценить PILIGRIM MD",
    "⭐ Evaluare": "⭐ Evaluați PILIGRIM MD",
    "🌐 Соцсети": "🌐 Наши социальные сети",
    "🌐 Rețele": "🌐 Rețele sociale",
}

def is_owner_chat(update):
    return (update.effective_chat.type == "private" and
            update.effective_chat.id == ADMIN_ID and update.effective_user.id == ADMIN_ID)


def user_menu(lang="ru", owner=False, staff_draft=False):
    # Customers keep the same four compact rows, with no administrator entry.
    if lang == "ro":
        rows = [
            [ASK_BUTTON["ro"]],
            ["🌍 Excursii", "📞 Contacte"],
            ["📸 Foto/video", "🏆 Galerie", "⭐ Evaluare"],
            ["🌐 Rețele", "🇷🇺 Русский", ASK_BUTTON["en"]],
        ]
        rows[1].append("🔐 Admin" if owner else "🔔 Abonare")
    else:
        rows = [
            [ASK_BUTTON["ru"]],
            ["🌍 Поездки", "📞 Контакты"],
            ["📸 Фото/видео", "🏆 Галерея", "⭐ Оценить"],
            ["🌐 Соцсети", "🇷🇴 Română", ASK_BUTTON["en"]],
        ]
        rows[1].append("🔐 Админ" if owner else "🔔 Подписка")
    if staff_draft and not owner:
        rows.append(["➕ Добавить поездку"])
    return keyboard(rows)


def main_menu_for(update, lang):
    return user_menu(lang, owner=is_owner_chat(update))

def admin_menu():
    return keyboard([
        ["➕ Добавить поездку", "📋 Мои поездки"],
        ["🌍 Каталог", "❌ Отмена"],
        ["🏠 Главное меню"],
    ])

def currency_menu():
    labels = list(TRIP_CURRENCIES)
    return keyboard([labels[:2], labels[2:], ["❌ Отмена", "🏠 Главное меню"]])

def trip_form_menu():
    return keyboard([["❌ Отмена", "🏠 Главное меню"]])

def social_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📘 Facebook", url="https://www.facebook.com/profile.php?id=100094503260340")],
        [InlineKeyboardButton("📸 Instagram", url="https://www.instagram.com/ekskursiipiligrimmoldova/")],
        [InlineKeyboardButton("📱 Viber", url="https://clck.ru/3Dfbyr")],
        [InlineKeyboardButton("✈️ Telegram", url="https://t.me/piligrimexcursii")],
    ])

def call_menu(lang="ru"):
    """Контакты PILIGRIM MD. Гостевую ссылку задаём в Render."""
    ro = lang == "ro"
    buttons = [
        InlineKeyboardButton(
            "📞 Sunați" if ro else "📞 Позвонить",
            callback_data="show_company_contact",
        )
    ]
    # The published site is public. Do not require an invite token to navigate.
    buttons.append(InlineKeyboardButton(
        "🌐 Site-ul nostru" if ro else "🌐 Наш сайт",
        url=SITE_BASE + ("/?lang=ro" if ro else "/?lang=ru"),
    ))
    return InlineKeyboardMarkup([buttons, [InlineKeyboardButton(
        "📲 Instalează aplicația" if ro else "📲 Установка приложения",
        url=SITE_BASE + ("/?install=1&lang=ro" if ro else "/?install=1&lang=ru"),
    )]])

async def show_company_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await context.bot.send_contact(chat_id=query.message.chat_id, phone_number="+37362110100", first_name="PILIGRIM MD")

def clear_trip(context):
    for key in ("adding_trip", "trip_data", "trip_step"):
        context.user_data.pop(key, None)

def clear_community(context):
    for key in ("community_submission", "community_step", "rating_message_id"):
        context.user_data.pop(key, None)

def clear_drafts(context):
    clear_trip(context)
    clear_community(context)
    context.user_data.pop('staff_trip_draft',None)
    for key in ('assistant_lang', 'assistant_trip_ids'):
        context.user_data.pop(key, None)

def lang_of(context):
    return context.user_data.get("lang", "ru")

# -------------------- СТАРТ И ЯЗЫК --------------------
LOCAL_TZ = ZoneInfo("Europe/Chisinau")


def welcome_text(lang, now=None):
    local = now.astimezone(LOCAL_TZ) if now is not None else datetime.now(LOCAL_TZ)
    hour = local.hour
    period = 0 if 5 <= hour < 12 else 1 if 12 <= hour < 18 else 2 if 18 <= hour < 23 else 3
    if lang == "ro":
        opening = ("Bună dimineața!", "Bună ziua!", "Bună seara!", "Bine ați venit!")[period]
        wish = ("O dimineață frumoasă", "O zi minunată", "O seară plăcută", "O noapte liniștită")[period]
        return f"{opening} ☀️ Bine ați venit la PILIGRIM MD!\n\n{wish} și călătorii pline de bucurie! Alegeți o excursie sau adresați o întrebare folosind butoanele de mai jos."
    opening = ("Доброе утро!", "Добрый день!", "Добрый вечер!", "Здравствуйте!")[period]
    wish = ("Прекрасного утра", "Замечательного дня", "Приятного вечера", "Спокойной ночи")[period]
    return f"{opening} 🌍 Добро пожаловать в PILIGRIM MD!\n\n{wish} и ярких путешествий! Выберите поездку или задайте нам вопрос с помощью кнопок внизу."


async def send_welcome(update, context, with_call=True, with_logo=True):
    lang = lang_of(context)
    now = datetime.now(LOCAL_TZ)
    greeting = welcome_text(lang, now)
    if not is_owner_chat(update):
        greeting += ("\n\n🔔 Abonare: primiți automat excursiile noi." if lang == "ro" else "\n\n🔔 Подписка: получайте новые поездки автоматически.")
    menu = await staff_trip_main_menu(update,lang)
    sent_logo = False
    if with_logo and LOGO_PATH.is_file():
        try:
            with LOGO_PATH.open("rb") as logo:
                await update.message.reply_photo(photo=logo, caption=greeting, reply_markup=menu)
            sent_logo = True
        except Exception as exc:
            logger.warning("Не удалось показать логотип (%s)", type(exc).__name__)
    if not sent_logo:
        await update.message.reply_text(greeting, reply_markup=menu)
    context.user_data["last_welcome_day"] = now.date().isoformat()
    if with_call:
        text = "📞 PILIGRIM MD · +373 621 10 100"
        await update.message.reply_text(text, reply_markup=call_menu(lang))


async def greet_on_first_interaction(update, context):
    # Opening an existing chat produces no Telegram Bot API event.
    # The first new message of the local day refreshes the keyboard and greeting.
    if update.effective_chat.type != "private" or context.user_data.get("adding_trip") or context.user_data.get("staff_trip_draft") or context.user_data.get("community_step"):
        return
    if update.message.text in ("🇷🇴 Română", "🇷🇺 Русский"):
        return  # The language handler sends the greeting itself.
    if context.user_data.get("last_welcome_day") != datetime.now(LOCAL_TZ).date().isoformat():
        await send_welcome(update, context, with_call=False, with_logo=False)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        return
    if context.args and context.args[0].startswith("auth_"):
        await tourist_auth_start(update, context)
        return
    clear_drafts(context)
    context.user_data.setdefault("lang", "ru")
    if context.args and context.args[0].startswith("staff_"):
        await staff_bind_start(update,context)
        return
    if context.args and context.args[0].startswith("seat_"):
        if update.effective_chat.type != "private":
            return
        try:
            from uuid import UUID
            token = str(UUID(context.args[0][5:]))
            linked = await booking_rpc("connect", token=token, chat=update.effective_chat.id)
        except Exception:
            linked = False
        await update.message.reply_text(
            "Уведомления о местах подключены. / Notificările privind locurile sunt activate."
            if linked else "Создайте новую ссылку в профиле. / Generați un link nou în profil."
        )
        return
    if context.args and context.args[0] in ("news_ru", "news_ro"):
        context.user_data["lang"] = context.args[0][-2:]
        await send_welcome(update, context, with_call=False, with_logo=False)
        await news_prompt(update, context)
        return
    if context.args and context.args[0] in ("ask_ru", "ask_ro", "ask_en"):
        if context.args[0][-2:] in ("ru", "ro"):
            context.user_data["lang"] = context.args[0][-2:]
        await send_welcome(update, context, with_call=False, with_logo=False)
        await begin_assistant(update, context, context.args[0][-2:])
        return
    await send_welcome(update, context)

async def change_language(update, context):
    clear_drafts(context)
    context.user_data["lang"] = "ro" if update.message.text == "🇷🇴 Română" else "ru"
    await send_welcome(update, context, with_call=False)

# -------------------- ОТЗЫВЫ И МАТЕРИАЛЫ ТУРИСТОВ --------------------
def finish_menu(lang="ru"):
    return keyboard([["✅ Gata", "❌ Anulare"]] if lang == "ro" else [["✅ Готово", "❌ Отмена"]])

def review_cancel_menu(lang="ru"):
    return keyboard([["❌ Anulare"]] if lang == "ro" else [["❌ Отмена"]])

def rating_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⭐" * n, callback_data=f"rating_{n}")] for n in range(5, 0, -1)
    ])

async def begin_media_submission(update, context):
    clear_drafts(context)
    lang = lang_of(context)
    context.user_data["community_submission"] = {"kind": "gallery", "media": []}
    context.user_data["community_step"] = "media"
    prompt = (
        "Trimiteți până la 10 fotografii sau videoclipuri. Materialele aprobate pot apărea în galerie. Apăsați «Gata»."
        if lang == "ro" else
        "Отправьте до 10 фотографий или видео. После проверки материалы могут появиться в галерее. Нажмите «Готово»."
    )
    await update.message.reply_text(prompt, reply_markup=finish_menu(lang))

async def begin_review(update, context):
    clear_drafts(context)
    lang = lang_of(context)
    context.user_data["community_submission"] = {"kind": "review", "media": []}
    context.user_data["community_step"] = "rating"
    await update.message.reply_text(
        "Recenzia aprobată poate apărea în galerie." if lang == "ro" else "После проверки ваш отзыв может появиться в галерее.",
        reply_markup=review_cancel_menu(lang),
    )
    sent = await update.message.reply_text(
        "Câte stele acordați PILIGRIM MD?" if lang == "ro" else "Сколько звёзд вы поставите PILIGRIM MD?",
        reply_markup=rating_keyboard(),
    )
    context.user_data["rating_message_id"] = sent.message_id

async def send_admin_submission(context, submission_id, payload):
    # Кнопки проверки появляются после отправки всех приложенных материалов.
    await context.bot.send_message(
        chat_id=ADMIN_ID,
        text=(f"🆕 Новая заявка #{submission_id}\n"
              f"Тип: {'Отзыв' if payload['kind'] == 'review' else 'Фото/видео'}\n"
              f"Имя: {payload['user_name']}\nTelegram: @{payload['username'] or '—'}\n"
              f"User ID: {payload['user_id']}\n"
              f"Оценка: {payload['rating'] or '—'} ⭐\nФайлов: {len(payload['media'])}"),
    )
    if payload["review_text"]:
        await context.bot.send_message(chat_id=ADMIN_ID, text=payload["review_text"])
    for item in payload["media"]:
        if item["type"] == "photo":
            await context.bot.send_photo(chat_id=ADMIN_ID, photo=item["file_id"])
        elif item["type"] == "video":
            await context.bot.send_video(chat_id=ADMIN_ID, video=item["file_id"])
    await context.bot.send_message(
        chat_id=ADMIN_ID, text=f"Проверка заявки #{submission_id}",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Одобрить", callback_data=f"moderate_approve_{submission_id}"),
            InlineKeyboardButton("❌ Отклонить", callback_data=f"moderate_reject_{submission_id}"),
        ]]),
    )

async def save_community_submission(update, context):
    submission = context.user_data.get("community_submission")
    if not submission:
        return
    user = update.effective_user
    lang = lang_of(context)
    payload = {
        "user_id": user.id, "user_name": user.full_name or "",
        "username": user.username or "", "lang": lang,
        "kind": submission["kind"], "rating": submission.get("rating"),
        "review_text": submission.get("review_text", ""), "media": submission.get("media", []),
        "status": "pending", "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        rows = db.table("community_submissions").insert(payload).execute().data or []
        submission_id = rows[0]["id"]
    except Exception:
        logger.exception("Не удалось сохранить материал/отзыв туриста")
        await update.message.reply_text(
            "Nu am putut salva. Apăsați «Gata» pentru a încerca din nou." if lang == "ro" else
            "Не удалось сохранить. Попробуйте позже, снова нажав «Готово».",
            reply_markup=finish_menu(lang),
        )
        return
    # Заявка уже сохранена: не вставляем её снова при ошибке уведомления.
    clear_community(context)
    try:
        await send_admin_submission(context, submission_id, payload)
    except Exception:
        logger.exception("Не удалось уведомить администратора о заявке %s", submission_id)
    await update.message.reply_text(
        "Mulțumim! Materialul a fost salvat pentru verificare." if lang == "ro" else
        "Спасибо! Материал сохранён для проверки администратором. Без одобрения он не появится в галерее.",
        reply_markup=main_menu_for(update, lang),
    )

async def handle_community_media(update, context):
    submission = context.user_data.get("community_submission")
    if not submission or context.user_data.get("community_step") != "media":
        return
    lang = lang_of(context)
    media = submission["media"]
    if len(media) >= MAX_MEDIA:
        await update.message.reply_text("Limita este de 10 fișiere." if lang == "ro" else "Можно отправить не более 10 файлов.")
        return
    if update.message.photo:
        media.append({"type": "photo", "file_id": update.message.photo[-1].file_id})
    elif update.message.video:
        media.append({"type": "video", "file_id": update.message.video.file_id})
    else:
        return
    await update.message.reply_text(
        f"Fișier primit ({len(media)}/{MAX_MEDIA})." if lang == "ro" else f"Файл получен ({len(media)}/{MAX_MEDIA}).",
        reply_markup=finish_menu(lang),
    )

async def show_approved_gallery(update, context):
    lang = lang_of(context)
    try:
        entries = (db.table("community_submissions")
                   .select("kind,rating,review_text,media,created_at")
                   .eq("status", "approved").order("created_at", desc=True).limit(20).execute().data or [])
        if not entries:
            await update.message.reply_text("Galeria va fi disponibilă în curând." if lang == "ro" else "Галерея пока пуста. Одобренные материалы появятся здесь.")
            return
        await update.message.reply_text("🏆 Galeria turiștilor PILIGRIM MD" if lang == "ro" else "🏆 Галерея туристов PILIGRIM MD")
        for entry in entries:
            parts = []
            if entry.get("rating"):
                parts.append("⭐" * entry["rating"] + f" {entry['rating']}/5")
            if entry.get("review_text"):
                parts.append(entry["review_text"])
            caption = "\n".join(parts) or ("Foto/video de la turiști" if lang == "ro" else "Фото и видео туристов")
            # Отзывы без фотографий тоже отображаются.
            for start_index in range(0, len(caption), 4000):
                await update.message.reply_text(caption[start_index:start_index + 4000])
            for item in entry.get("media") or []:
                try:
                    if item.get("type") == "photo":
                        await update.message.reply_photo(photo=item["file_id"])
                    elif item.get("type") == "video":
                        await update.message.reply_video(video=item["file_id"])
                except Exception:
                    logger.exception("Не удалось показать файл из галереи")
    except Exception:
        logger.exception("Ошибка загрузки галереи")
        await update.message.reply_text("Galeria nu este disponibilă momentan." if lang == "ro" else "Не удалось загрузить галерею. Попробуйте позже.")

async def handle_rating_and_moderation(update, context):
    query = update.callback_query
    data = query.data or ""
    if data.startswith("rating_"):
        submission = context.user_data.get("community_submission")
        if (not submission or context.user_data.get("community_step") != "rating"
                or context.user_data.get("rating_message_id") != query.message.message_id):
            await query.answer("Сессия оценки завершена.", show_alert=True)
            return
        rating = int(data.split("_")[1])
        if rating not in range(1, 6):
            await query.answer("Неверная оценка.")
            return
        submission["rating"] = rating
        context.user_data["community_step"] = "review_text"
        await query.answer()
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            logger.info("Не удалось убрать кнопки оценки")
        await query.message.reply_text(
            "Scrieți recenzia sau trimiteți «Sari peste»." if lang_of(context) == "ro" else
            "Напишите отзыв или отправьте «Пропустить».",
            reply_markup=review_cancel_menu(lang_of(context)),
        )
        return
    if query.from_user.id != ADMIN_ID:
        await query.answer("Доступ запрещён.", show_alert=True)
        return
    _, action, submission_id = data.split("_", 2)
    status = "approved" if action == "approve" else "rejected"
    try:
        rows = (db.table("community_submissions").update({
            "status": status, "moderated_at": datetime.now(timezone.utc).isoformat(), "moderated_by": ADMIN_ID,
        }).eq("id", int(submission_id)).eq("status", "pending").execute().data or [])
    except Exception:
        logger.exception("Ошибка модерации заявки %s", submission_id)
        await query.answer("Не удалось обновить статус.", show_alert=True)
        return
    if not rows:
        await query.answer("Заявка уже обработана или не найдена.", show_alert=True)
        return
    await query.answer("Одобрено" if status == "approved" else "Отклонено")
    try:
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(f"Заявка #{submission_id}: {'одобрена' if status == 'approved' else 'отклонена'}.")
    except Exception:
        logger.exception("Не удалось обновить сообщение модерации")
    try:
        row = rows[0]
        if row.get("lang") == "ro":
            notice = "Materialul dvs. a fost aprobat. Mulțumim!" if status == "approved" else "Materialul dvs. nu a trecut moderarea. Mulțumim."
        else:
            notice = "Ваш материал одобрен командой PILIGRIM MD. Спасибо!" if status == "approved" else "Спасибо за отправку. Материал не прошёл модерацию."
        await context.bot.send_message(chat_id=row["user_id"], text=notice)
    except Exception:
        logger.info("Не удалось уведомить автора заявки %s", submission_id)

# Operator only: separate create-hidden-draft flow. Never use owner save_trip or direct table writes.
STAFF_DRAFT_URL=SITE_BASE.rstrip("/")+"/api/internal/staff-trip-draft"
STAFF_SAVE_BUTTON="✅ Сохранить черновик"
STAFF_RETRY_BUTTON="🔁 Повторить сохранение"
async def staff_trip_authorized(update):
    if os.getenv("STAFF_TRIP_DRAFT_ENABLED")!="1":return None
    chat=getattr(update,"effective_chat",None);user=getattr(update,"effective_user",None);msg=getattr(update,"message",None)
    cid=getattr(chat,"id",None)
    if getattr(chat,"type",None)!="private" or type(cid) is not int or cid<=0 or cid==ADMIN_ID or getattr(user,"id",None)!=cid or getattr(msg,"chat_id",None)!=cid:return None
    try:
        if await staff_gate(drafts=True) and await staff_rpc("authorize",chat=cid) is True and await staff_gate(drafts=True):return cid
    except Exception:pass
    return None

async def staff_trip_main_menu(update,lang):
    if is_owner_chat(update):return main_menu_for(update,lang)
    return user_menu(lang,staff_draft=bool(await staff_trip_authorized(update)))

def staff_trip_menu():
    return keyboard([["➕ Добавить поездку"],["🏠 Главное меню"]])

async def ask_staff_trip(update,context):
    state=context.user_data["staff_trip_draft"]
    step=state["step"];key,question=STAFF_TRIP_FIELDS[step]
    if key=="currency":menu=currency_menu()
    elif key=="vehicle":menu=keyboard([["Автобус","Микроавтобус"],["Поезд","Самолёт"],["Уточняется"],["❌ Отмена","🏠 Главное меню"]])
    else:menu=trip_form_menu()
    await update.message.reply_text(question,reply_markup=menu)

async def start_staff_trip(update,context):
    if not await staff_trip_authorized(update):
        await update.message.reply_text("Доступ запрещён.");return
    clear_drafts(context)
    context.user_data["staff_trip_draft"]={"step":0,"trip":{},"request":str(uuid4())}
    await update.message.reply_text("Создание скрытого черновика поездки. Публикация и аванс остаются в действующем рабочем кабинете.")
    await ask_staff_trip(update,context)

async def submit_staff_trip(chat,request,trip):
    secret=os.getenv("STAFF_BOT_AUTH_SECRET","")
    if not re.fullmatch(r"[0-9a-f]{64}",secret):return None
    def run():
        raw=json.dumps({"chat":chat,"ownerChat":ADMIN_ID,"request":request,"confirmed":True,"trip":trip},ensure_ascii=False).encode()
        req=Request(STAFF_DRAFT_URL,method="POST",data=raw,headers={"X-Piligrim-Staff-Bot":secret,"Content-Type":"application/json","Accept":"application/json"})
        try:
            with build_opener(NoRedirect()).open(req,timeout=18) as res:
                data=res.read(4097)
                if len(data)>4096:return None
                v=json.loads(data)
                if isinstance(v,dict) and type(v.get("id")) is int and v["id"]>0 and v.get("status") in ("draft","existing"):
                    return {"id":v["id"],"status":v["status"],"replayed":v.get("replayed") is True}
        except HTTPError as exc:
            try:
                v=json.loads(exc.read(4097))
                if exc.code==409 and v.get("error")=="duplicateExisting":return {"error":"duplicateExisting"}
                if exc.code==403:return {"error":"denied"}
            except Exception:pass
        except Exception:pass
        return None
    return await asyncio.to_thread(run)

async def handle_staff_trip(update,context,msg):
    chat=await staff_trip_authorized(update)
    if not chat:
        state=context.user_data.pop("staff_trip_draft",None)
        text="Рабочий доступ недоступен. Новая попытка не отправлена."+(" Если предыдущее сохранение прошло, черновик останется в рабочем кабинете." if state and state.get("attempted") else "")
        await update.message.reply_text(text,reply_markup=main_menu_for(update,lang_of(context)))
        return
    state=context.user_data.get("staff_trip_draft")
    if not state:return
    if state["step"]>=len(STAFF_TRIP_FIELDS):
        if msg not in (STAFF_SAVE_BUTTON,STAFF_RETRY_BUTTON):
            await update.message.reply_text("Нажмите «Сохранить черновик» или «Отмена».",reply_markup=keyboard([[STAFF_SAVE_BUTTON],["❌ Отмена"]]))
            return
        try:trip=validate_staff_trip(state["trip"])
        except ValueError:
            context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Проверьте дату и данные. Начните оформление заново.",reply_markup=staff_trip_menu());return
        # Recheck immediately before sending; server also rechecks R2 and actual DB binding.
        chat=await staff_trip_authorized(update)
        if not chat:
            context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Доступ отозван или недоступен.");return
        state["attempted"]=True
        result=await submit_staff_trip(chat,state["request"],trip)
        if not result:
            await update.message.reply_text("Сохранение не подтверждено. Повторите тем же запросом: повтор не создаст вторую поездку.",reply_markup=keyboard([[STAFF_RETRY_BUTTON],["❌ Отмена"]]))
            return
        if result.get("error")=="duplicateExisting":
            context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Такая поездка уже существует. Проверьте черновики в рабочем кабинете сайта.",reply_markup=staff_trip_menu());return
        if result.get("error")=="denied":
            context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Рабочий доступ недоступен.");return
        context.user_data.pop("staff_trip_draft",None)
        text=("Этот черновик уже существует" if result["replayed"] or result["status"]=="existing" else "✅ Скрытый черновик сохранён")+" · № "+str(result["id"])+". Публикация из Telegram не выполнялась. Владелец утверждает аванс в рабочем кабинете."
        await update.message.reply_text(text,reply_markup=await staff_trip_main_menu(update,lang_of(context)))
        return
    key,_=STAFF_TRIP_FIELDS[state["step"]]
    try:state["trip"][key]=parse_staff_trip(key,msg,state["trip"])
    except ValueError as e:await update.message.reply_text(str(e));return
    state["step"]+=1
    if state["step"]==len(STAFF_TRIP_FIELDS):
        await update.message.reply_text(staff_trip_summary(state["trip"]),reply_markup=keyboard([[STAFF_SAVE_BUTTON],["❌ Отмена"]]))
    else:await ask_staff_trip(update,context)

# -------------------- ДОБАВЛЕНИЕ ПОЕЗДКИ --------------------
def start_add_trip(context):
    clear_drafts(context)
    context.user_data["adding_trip"] = True
    context.user_data["trip_data"] = {}
    context.user_data["trip_step"] = 0

async def ask_trip_question(update, context):
    questions = [
        "Введите название поездки на русском:",
        "Введите название поездки на румынском:",
        "Введите описание поездки на русском:",
        "Введите описание поездки на румынском:",
        "Введите страну:", "Введите маршрут:",
        "Введите дату поездки в формате ГГГГ-ММ-ДД:",
        "Введите время отправления в формате ЧЧ:ММ:",
        "💰 Выберите валюту поездки:",
        "Введите цену:", "Введите количество свободных мест или отправьте «-» для 50 мест.",
        "Отправьте фотографию поездки или напишите «Пропустить».",
    ]
    step = context.user_data["trip_step"]
    if step == TRIP_CURRENCY_STEP:
        await update.message.reply_text(questions[step], reply_markup=currency_menu())
    elif step == TRIP_PRICE_STEP:
        currency = context.user_data["trip_data"]["currency"]
        await update.message.reply_text(f"Введите цену поездки в {currency} (только сумму):", reply_markup=trip_form_menu())
    elif step == TRIP_PHOTO_STEP:
        await update.message.reply_text(questions[step], reply_markup=keyboard([["Пропустить"], ["❌ Отмена", "🏠 Главное меню"]]))
    else:
        await update.message.reply_text(questions[step], reply_markup=trip_form_menu())

async def save_trip(update, context):
    if update.effective_user.id != ADMIN_ID:
        return
    data = context.user_data["trip_data"]
    trip = {
        "title_ru": data["title_ru"], "title_ro": data["title_ro"],
        "description_ru": data["description_ru"], "description_ro": data["description_ro"],
        "country": data["country"], "route": data["route"],
        "departure_date": data["departure_date"], "departure_time": data["departure_time"],
        "price": data["price"], "currency": data["currency"],
        "available_seats": data["available_seats"], "photo_urls": data.get("photo_urls", []),
        "is_published": True,
    }
    try:
        db.table("trips").insert(trip).execute()
    except Exception:
        logger.exception("Ошибка сохранения поездки")
        await update.message.reply_text("❌ Не удалось сохранить поездку. Проверьте Supabase и попробуйте снова.")
        return
    clear_trip(context)
    await update.message.reply_text("✅ Поездка успешно добавлена и опубликована!", reply_markup=admin_menu())

async def handle_photo(update, context):
    if context.user_data.get("staff_trip_draft"):
        if await staff_trip_authorized(update):await update.message.reply_text("Фото добавьте в рабочем кабинете после сохранения черновика. Продолжите ввод данных.")
        else:context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Рабочий доступ недоступен.")
        return
    if context.user_data.get("community_step") == "media":
        await handle_community_media(update, context)
        return
    if update.effective_user.id == ADMIN_ID and context.user_data.get("adding_trip") and context.user_data.get("trip_step") == TRIP_PHOTO_STEP:
        context.user_data["trip_data"]["photo_urls"] = [update.message.photo[-1].file_id]
        await save_trip(update, context)

async def handle_video(update, context):
    if context.user_data.get("staff_trip_draft"):
        if await staff_trip_authorized(update):await update.message.reply_text("Видео можно добавить в рабочем кабинете после сохранения черновика.")
        else:context.user_data.pop("staff_trip_draft",None);await update.message.reply_text("Рабочий доступ недоступен.")
        return
    await handle_community_media(update, context)

async def handle_trip_text(update, context, msg):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Доступ запрещён.")
        return
    step = context.user_data["trip_step"]
    data = context.user_data["trip_data"]
    fields = ["title_ru", "title_ro", "description_ru", "description_ro", "country", "route", "departure_date", "departure_time", "currency", "price", "available_seats"]
    if step == TRIP_CURRENCY_STEP:
        currency = TRIP_CURRENCIES.get(msg, msg.upper())
        if currency not in TRIP_CURRENCIES.values():
            await update.message.reply_text("Пожалуйста, выберите MDL, USD, EUR или RON.", reply_markup=currency_menu())
            return
        data["currency"] = currency
    elif step == TRIP_PHOTO_STEP:
        if msg.lower() in ("пропустить", "skip", "пропустить фото"):
            data["photo_urls"] = []
            await save_trip(update, context)
        else:
            await update.message.reply_text("Отправьте фотографию или нажмите «Пропустить».")
        return
    else:
        try:
            value = msg
            if step == 6:
                value = datetime.strptime(msg, "%Y-%m-%d").date().isoformat()
            elif step == 7:
                value = datetime.strptime(msg, "%H:%M").strftime("%H:%M")
            elif step == TRIP_PRICE_STEP:
                value = float(msg.replace(",", "."))
                if not math.isfinite(value) or value < 0:
                    raise ValueError()
            elif step == TRIP_SEATS_STEP:
                value = 50 if msg.strip() == "-" else int(msg)
                if value < 0:
                    raise ValueError()
            if not msg:
                raise ValueError()
            data[fields[step]] = value
        except ValueError:
            await update.message.reply_text("Неверный формат. Попробуйте ещё раз.")
            return
    context.user_data["trip_step"] += 1
    await ask_trip_question(update, context)

# -------------------- СПИСОК ПОЕЗДОК --------------------
# The website now stores its cover images in site_cover instead of photo_urls.
# Fetch only the fixed public cover endpoint; don't follow arbitrary redirects.
_cover_file_ids = {}


def cover_url(trip):
    cover = str(trip.get("site_cover") or "")
    if re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", cover):
        return SITE_BASE + "/cover/" + cover
    return None


def download_cover(url):
    request = Request(url, headers={"User-Agent": "PiligrimTelegramBot/1.0", "Accept": "image/*"})
    with build_opener(NoRedirect()).open(request, timeout=10) as response:
        kind = response.headers.get_content_type()
        data = response.read(10_000_001)
    if not data or len(data) > 10_000_000 or kind not in ("image/jpeg", "image/png"):
        raise ValueError("Invalid or unsupported cover image")
    return data, "cover.jpg" if kind == "image/jpeg" else "cover.png"


def trip_value(trip, key, lang):
    extra = trip.get("extra") or {}
    return str((extra.get(key + "_en") if lang == "en" else None) or
               trip.get(key + "_" + lang) or trip.get(key + "_ru") or
               trip.get(key + "_ro") or "")


def trip_card(trip, lang):
    ro = lang == "ro"
    title = trip_value(trip, "title", lang) or ("Excursie" if ro else "Поездка")
    description = trip_value(trip, "description", lang)
    price = trip.get("price")
    if isinstance(price, float) and price.is_integer():
        price = int(price)
    date = str(trip.get("departure_date") or "")
    try:
        date = datetime.fromisoformat(date).strftime("%d.%m.%Y")
    except ValueError:
        pass
    time = str(trip.get("departure_time") or "")[:5]
    walking = (trip.get("extra") or {}).get("vehicle") == "walk"
    header = [f"🚶 {title}" if walking else f"✈️ {title}"]
    if walking:
        header.append("Tur pietonal · fără transport" if ro else "Пешая прогулка · без транспорта")
    for value, label in (
        (trip.get("country"), "🌍 Țara" if ro else "🌍 Страна"),
        (trip_value(trip, "route", lang) or trip.get("route"), "🗺 Traseu" if ro else "🗺 Маршрут"),
        (" · ".join(x for x in (date, time) if x), "📅 Data și ora" if ro else "📅 Дата и время"),
        (f"{price} {trip.get('currency') or 'MDL'}" if price is not None else "", "💰 Preț" if ro else "💰 Цена"),
        (trip.get("available_seats"), "👥 Locuri disponibile" if ro else "👥 Свободных мест"),
    ):
        if value is not None and value != "":
            header.append(f"{label}: {value}")
    return "\n".join(header), description


def message_chunks(text, limit=3800):
    # Conservative UTF-16 length limit; preserve all paragraphs and characters.
    while len(text.encode("utf-16-le")) // 2 > limit:
        size = 0
        end = 0
        for end, char in enumerate(text):
            size += 2 if ord(char) > 0xFFFF else 1
            if size > limit:
                break
        line = text.rfind("\n", 0, end)
        cut = line + 1 if line >= end // 2 else end
        yield text[:cut]
        text = text[cut:]
    if text:
        yield text


async def telegram_send(method, **kwargs):
    # Telegram can temporarily rate-limit a long catalogue.
    for attempt in range(3):
        try:
            return await method(**kwargs)
        except RetryAfter as exc:
            if attempt == 2:
                raise
            delay = exc.retry_after
            await asyncio.sleep((delay.total_seconds() if hasattr(delay, "total_seconds") else delay) + 1)


async def show_trip_photo(message, trip, caption):
    url = cover_url(trip)
    if url:
        # A file_id from Telegram avoids a repeated upload for every visitor.
        try:
            if url in _cover_file_ids:
                result = await telegram_send(message.reply_photo, photo=_cover_file_ids[url], caption=caption)
            else:
                # Upload actual website bytes so Telegram does not need to fetch the site.
                try:
                    data, filename = await asyncio.to_thread(download_cover, url)
                    photo = InputFile(data, filename=filename)
                except Exception:
                    photo = url
                result = await telegram_send(message.reply_photo, photo=photo, caption=caption)
            if getattr(result, "photo", None):
                if len(_cover_file_ids) >= 128:
                    _cover_file_ids.clear()
                _cover_file_ids[url] = result.photo[-1].file_id
            return True
        except RetryAfter:
            raise
        except Exception as exc:
            _cover_file_ids.pop(url, None)
            logger.warning("Unable to send current trip cover id=%s (%s)", trip.get("id"), type(exc).__name__)
    # Preserve the legacy Telegram file-ID / photo URL workflow if present.
    for photo in (trip.get("photo_urls") or [])[:2]:
        try:
            await telegram_send(message.reply_photo, photo=photo, caption=caption)
            return True
        except RetryAfter:
            raise
        except Exception:
            continue
    return False


def database_trips(admin):
    query = db.table("trips").select("*")
    if not admin:
        query = query.eq("is_published", True)
    return query.order("departure_date").execute().data or []


async def show_trips(update, context, admin=False):
    lang = "ru" if admin else lang_of(context)
    ro = lang == "ro"
    try:
        if admin and not is_owner_chat(update):
            await update.message.reply_text("Доступ запрещён.")
            return
        if admin:
            trips = await asyncio.to_thread(database_trips, True)
        else:
            try:
                trips = await asyncio.to_thread(current_trips)
            except Exception:
                # Keep published trips available if the website API is temporarily offline.
                logger.warning("Public trip catalogue unavailable; falling back to published database rows")
                trips = await asyncio.to_thread(database_trips, False)
            trips = upcoming(trips, datetime.now(LOCAL_TZ).date())
        if not trips:
            await update.message.reply_text("Momentan nu sunt excursii." if ro else "Пока поездок нет.")
            return
        photos = 0
        for trip in trips:
            header, description = trip_card(trip, lang)
            # Put the photograph and key details first, then the entire original website description.
            caption = next(message_chunks(header, 1000))
            has_photo = await show_trip_photo(update.message, trip, caption)
            photos += int(has_photo)
            if not has_photo or caption != header:
                await telegram_send(update.message.reply_text, text=header, disable_web_page_preview=True)
            button = None
            if not admin or trip.get("is_published"):
                button = InlineKeyboardMarkup([[InlineKeyboardButton(
                    "Detalii și înscriere" if ro else "Подробнее и запись",
                    url=f"{SITE_BASE}/?trip={trip['id']}&lang={lang}")]])
            chunks = list(message_chunks(description))
            if not chunks:
                chunks = ["Detalii pe site." if ro else "Подробности на сайте."]
            for index, chunk in enumerate(chunks):
                await telegram_send(update.message.reply_text, text=chunk, disable_web_page_preview=True,
                                    reply_markup=button if index == len(chunks) - 1 else None)
        logger.info("Trip catalogue delivered: trips=%s photos=%s admin=%s", len(trips), photos, admin)
    except Exception as exc:
        logger.warning("Trip catalogue delivery interrupted (%s)", type(exc).__name__)
        await update.message.reply_text("Nu am putut încărca toate excursiile. Încercați din nou." if ro else "Не удалось загрузить все поездки. Попробуйте ещё раз.")


# -------------------- ПУБЛИЧНЫЙ ПОМОЩНИК --------------------
async def begin_assistant(update, context, lang=None):
    # Group chats never receive automatic tourist answers. Existing flows keep priority.
    if update.effective_chat.type != "private" or update.effective_chat.id != update.effective_user.id:
        return
    if context.user_data.get("adding_trip") or context.user_data.get("community_step"):
        await update.message.reply_text(
            "Terminați sau anulați acțiunea curentă înainte de a adresa o întrebare. / "
            "Завершите или отмените текущее действие перед тем, как задать вопрос."
        )
        return
    lang = lang or context.user_data.get("assistant_lang") or lang_of(context)
    context.user_data["assistant_lang"] = lang
    context.user_data.pop("assistant_trip_ids", None)
    await update.message.reply_text(INTRO[lang], reply_markup=main_menu_for(update, lang_of(context)),
                                    disable_web_page_preview=True)


async def handle_assistant_question(update, context, text):
    if update.effective_chat.type != "private" or update.effective_chat.id != update.effective_user.id:
        return
    lang = question_language(text, context.user_data.get("assistant_lang") or lang_of(context))
    try:
        result = await asyncio.to_thread(
            public_answer, text, lang, context.user_data.get("assistant_trip_ids", ())
        )
    except Exception:
        # Never log a customer's question, which might contain personal information.
        logger.warning("Public assistant could not build an answer")
        context.user_data.pop("assistant_trip_ids", None)
        await update.message.reply_text(ASSIST_TEXT[lang]["unavailable"] + "\n\n" + assistant_contact(lang),
                                        reply_markup=main_menu_for(update, lang_of(context)), disable_web_page_preview=True)
        return
    context.user_data["assistant_lang"] = lang
    context.user_data["assistant_trip_ids"] = result.trip_ids
    await update.message.reply_text(result.text, reply_markup=main_menu_for(update, lang_of(context)),
                                    disable_web_page_preview=True)


async def ask_command(update, context):
    if context.user_data.get("adding_trip") or context.user_data.get("community_step") or not context.args:
        await begin_assistant(update, context)
    else:
        await handle_assistant_question(update, context, " ".join(context.args))


# -------------------- ОБРАБОТКА ТЕКСТА --------------------
async def admin_panel(update, context):
    if not is_owner_chat(update):
        if await staff_trip_authorized(update):
            clear_drafts(context)
            await update.message.reply_text("Рабочий кабинет PILIGRIM MD · только создание черновика",reply_markup=staff_trip_menu())
        else:await update.message.reply_text("Доступ запрещён.")
        return
    clear_drafts(context)
    await update.message.reply_text("Панель администратора PILIGRIM MD", reply_markup=admin_menu())

async def handle_text(update, context):
    msg = update.message.text.strip()
    msg = MENU_ALIASES.get(msg, msg)
    user_id = update.effective_user.id
    lang = lang_of(context)
    if msg in ("🏠 Главное меню", "🏠 Meniul principal"):
        clear_drafts(context)
        await update.message.reply_text("Meniul principal PILIGRIM MD" if lang == "ro" else "Главное меню PILIGRIM MD", reply_markup=await staff_trip_main_menu(update, lang))
        return
    if msg in ("❌ Отмена", "❌ Anulare"):
        was_trip = context.user_data.get("adding_trip") and user_id == ADMIN_ID
        staff_pending=context.user_data.get("staff_trip_draft",{}).get("attempted")
        clear_drafts(context)
        cancel_text=("Диалог отменён. Если предыдущий запрос уже сохранён, черновик останется в кабинете." if staff_pending else "Acțiune anulată." if lang == "ro" else "Действие отменено.")
        await update.message.reply_text(cancel_text, reply_markup=admin_menu() if was_trip else await staff_trip_main_menu(update, lang))
        return
    if context.user_data.get('staff_trip_draft'):
        await handle_staff_trip(update,context,msg)
        return
    if msg in ("🇷🇴 Română", "🇷🇺 Русский"):
        await change_language(update, context)
        return
    if msg in ASK_BUTTON_ALIASES:
        await begin_assistant(update, context, ASK_BUTTON_ALIASES[msg])
        return
    if msg in ("🔔 Подписка", "🔔 Abonare"):
        await news_prompt(update, context)
        return
    if msg in ("🔐 Администратор", "🔐 Administrator"):
        await admin_panel(update, context)
        return
    if msg == "➕ Добавить поездку":
        if user_id != ADMIN_ID:
            await start_staff_trip(update,context)
            return
        start_add_trip(context)
        await ask_trip_question(update, context)
        return
    if context.user_data.get("adding_trip"):
        await handle_trip_text(update, context, msg)
        return
    if msg in ("📸 Фото и видео туристов", "📸 Foto și video de la turiști"):
        await begin_media_submission(update, context)
        return
    if msg in ("⭐ Оценить PILIGRIM MD", "⭐ Evaluați PILIGRIM MD"):
        await begin_review(update, context)
        return
    if msg in ("🏆 Галерея туристов", "🏆 Galeria turiștilor"):
        await show_approved_gallery(update, context)
        return
    step = context.user_data.get("community_step")
    if step == "rating":
        await update.message.reply_text("Alegeți stelele de mai sus." if lang == "ro" else "Выберите количество звёзд выше.")
        return
    if step == "review_text":
        submission = context.user_data["community_submission"]
        if msg.lower() not in ("пропустить", "sari peste", "skip"):
            submission["review_text"] = msg
        context.user_data["community_step"] = "media"
        await update.message.reply_text(
            "Trimiteți foto/video (opțional), apoi apăsați «Gata»." if lang == "ro" else
            "При желании добавьте фото или видео, затем нажмите «Готово».",
            reply_markup=finish_menu(lang),
        )
        return
    if step == "media":
        if msg in ("✅ Готово", "✅ Gata"):
            submission = context.user_data["community_submission"]
            if submission["kind"] == "gallery" and not submission["media"]:
                await update.message.reply_text("Trimiteți cel puțin un fișier." if lang == "ro" else "Сначала отправьте хотя бы один файл.")
                return
            await save_community_submission(update, context)
        else:
            await update.message.reply_text("Trimiteți foto/video sau apăsați «Gata»." if lang == "ro" else "Отправьте фото/видео или нажмите «Готово».")
        return
    if msg in ("🌐 Наши социальные сети", "🌐 Rețele sociale"):
        await update.message.reply_text(
            "🌍 Urmăriți călătoriile PILIGRIM MD!\nNoutăți, fotografii, excursii și oferte speciale." if lang == "ro" else
            "🌍 Следите за путешествиями PILIGRIM MD!\nНовости, фотографии, экскурсии и специальные предложения.",
            reply_markup=social_menu(),
        )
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
        await update.message.reply_text(
            "📞 PILIGRIM MD · +373 621 10 100\nInformații și rezervări" if lang == "ro" else
            "📞 PILIGRIM MD · +373 621 10 100\nИнформация о поездках и бронирование",
            reply_markup=call_menu(lang),
        )
        return
    await handle_assistant_question(update, context, msg)

# -------------------- ЗАЯВКИ С САЙТА --------------------
BOOKING_PANEL = "https://piligrim-md.ratedabode64.chatgpt.site/admin#orders"
_booking_task = None
_booking_client = None


_change_loop = None
_change_bot = None

async def trip_change_rpc(op, **payload):
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc("piligrim_trip_change_delivery", {"op":op,"p":payload}).execute().data
    async with _booking_lock:
        return await asyncio.to_thread(run)

async def change_email(address, text):
    # Existing SMTP infrastructure only if already configured; no new service or fee.
    if not all(os.getenv("SMTP_"+k) for k in ("USER","PASSWORD","HOST","FROM")):
        raise NotAttempted()
    import smtplib
    import ssl
    from email.message import EmailMessage
    def send():
        msg=EmailMessage()
        msg["From"]=os.environ["SMTP_FROM"];msg["To"]=address
        msg["Subject"]="PILIGRIM MD · Important trip update"
        msg.set_content(text)
        port=int(os.getenv("SMTP_PORT","465"))
        cls=smtplib.SMTP_SSL if port==465 else smtplib.SMTP
        opts={"context":ssl.create_default_context()} if port==465 else {}
        try:
            with cls(os.environ["SMTP_HOST"],port,timeout=15,**opts) as smtp:
                if port!=465:smtp.starttls(context=ssl.create_default_context())
                smtp.login(os.environ["SMTP_USER"],os.environ["SMTP_PASSWORD"])
                refused=smtp.send_message(msg,to_addrs=[address])
                if refused:raise DefinitiveRefusal()
        except smtplib.SMTPRecipientsRefused:
            raise DefinitiveRefusal() from None
    await asyncio.to_thread(send)

@web.route("/internal/trip-changes/run",methods=["POST"])
def trigger_trip_changes():
    secret=os.getenv("TRIP_CHANGE_TRIGGER_SECRET","")
    supplied=request.headers.get("x-piligrim-change-trigger","")
    if os.getenv("TRIP_CHANGE_ENABLED")!="1" or not re.fullmatch(r"[0-9a-f]{64}",secret) or not hmac.compare_digest(secret,supplied):
        return jsonify({"error":"unavailable"}),403,{"Cache-Control":"no-store"}
    if _change_loop is None or _change_bot is None or not _change_loop.is_running():
        return jsonify({"status":"pending"}),503,{"Cache-Control":"no-store"}
    # Schedule real due work only, even if caller times out. SQL locks prevent duplicate attempts.
    future=asyncio.run_coroutine_threadsafe(run_due(trip_change_rpc,_change_bot,change_email),_change_loop)
    try:
        result=future.result(timeout=20)
        return jsonify(result),200,{"Cache-Control":"no-store"}
    except Exception:
        return jsonify({"status":"pending_or_unknown"}),503,{"Cache-Control":"no-store"}

async def booking_rpc(op, **payload):
    # Последовательный доступ к отдельному клиенту из фонового потока.
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc(
            "piligrim_bookings", {"op": op, "payload": payload}
        ).execute().data

    async with _booking_lock:
        return await asyncio.to_thread(run)


def ticket_info(data, ro=False):
    train = data.get("vehicle") == "train"
    vehicle = ("Tren" if ro else "Поезд") if train else ("Avion" if ro else "Самолёт")
    lines = [vehicle]
    for ticket in data.get("tickets") or []:
        coach = (("vagon " if ro else "вагон ") + ticket["coach"] + ", ") if train else ""
        lines.append(ticket["passenger"] + " — " + coach + ("loc " if ro else "место ") + ticket["seat"])
    if len(lines) == 1:
        lines.append("Locurile vor fi indicate după emiterea biletelor." if ro else "Места укажем после оформления билетов.")
    return "\n".join(lines)


def booking_text(item):
    t = item["trip_snapshot"]
    date = ".".join(str(t["date"]).split("-")[::-1])
    time = str(t.get("time") or "")[:5]
    total = ""
    if t.get("price") is not None:
        amount = Decimal(str(t["total"])) if "total" in t else Decimal(str(t["price"])) * item["passengers"]
        total = f"\n💰 Итого: {amount:.2f} {t.get('currency') or 'MDL'}"
    walking = item.get("vehicle") == "walk"
    if t.get("personal"):
        total += f" · скидка на {'одного участника' if walking else 'одно место'} {t['personal']}%"
    seating = ticket_info(item) if item.get("vehicle") in ("train","plane") else ("Номера участников (пешая прогулка, без транспорта): " if walking else "Номера мест: ") + ", ".join(map(str, item.get("numbers") or []))
    return (
        f"📩 Заявка с сайта №{item['id']}\n"
        f"🌍 {str(t['title'])[:300]}\n"
        f"📅 {date} {time}\n"
        f"👤 {item['customer_name']} ({item['language'].upper()})\n"
        f"📞 {item['phone']}\n"
        f"👥 {'Участников' if walking else 'Мест'}: {item['passengers']}{total}\n\n"
        f"{seating}\n"
        "Сообщите клиенту решение по телефону."
    )


async def deliver_booking(bot):
    item = await booking_rpc("claim")
    if not item:
        return False
    number = item["id"]
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Подтвердить", callback_data=f"book_confirm_{number}"),
         InlineKeyboardButton("❌ Отклонить", callback_data=f"book_reject_{number}")],
        [InlineKeyboardButton("Открыть заявки", url=BOOKING_PANEL)],
    ])
    await bot.send_message(
        chat_id=ADMIN_ID, text=booking_text(item), reply_markup=keyboard,
        disable_web_page_preview=True,
    )
    await booking_rpc("sent", id=number, lease_id=item["lease_id"])
    return True


def receipt_mail(address, text):
    import smtplib
    import ssl
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = os.environ["SMTP_FROM"]
    msg["To"] = address
    msg["Subject"] = "PILIGRIM MD · Бронирование / Rezervare"
    msg.set_content(text)
    port = int(os.getenv("SMTP_PORT", "465"))
    cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    opts = {"context": ssl.create_default_context()} if port == 465 else {}
    with cls(os.environ["SMTP_HOST"], port, timeout=15, **opts) as smtp:
        if port != 465:
            smtp.starttls(context=ssl.create_default_context())
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(msg, to_addrs=[address])


async def send_receipt(bot):
    data = await booking_rpc("receipt")
    if not data:
        return False
    t = data["trip"]
    ro = data["language"] == "ro"
    title = (data.get("title_ro") if ro else None) or t["title"]
    when = ".".join(t["date"].split("-")[::-1]) + " " + (t.get("time") or "")[:5]
    seats = ", ".join(map(str, (data.get("numbers") or [])))
    label = "Locuri alocate automat" if ro else "Пассажирские места назначены автоматически"
    state = ("Rezervare confirmată" if ro else "Бронь подтверждена") if data["status"] == "confirmed" else (
        "Cererea a fost înregistrată și așteaptă confirmarea administratorului." if ro else
        "Заявка зарегистрирована и ожидает подтверждения администратора.")
    vehicle = {"bus": "Autocar" if ro else "Автобус", "mini": "Microbuz" if ro else "Микроавтобус"}.get(data.get("vehicle"))
    if vehicle:
        when += "\n" + vehicle
    if len((data.get("numbers") or [])) == 1:
        label = "Loc alocat automat" if ro else "Ваше место"
    if data.get("vehicle") == "walk":
        when += "\n" + ("Tur pietonal · fără transport" if ro else "Пешая прогулка · без транспорта")
        label = "Numerele participanților (doar pentru evidență)" if ro else "Номера участников (только для учёта)"
    text = f"PILIGRIM MD · № {data['id']}\n{title}\n{when}\n{label}: № {seats}\n{state}"
    if data.get("vehicle") in ("train", "plane"):
        text = f"PILIGRIM MD · № {data['id']}\n{title}\n{when}\n{ticket_info(data, ro)}\n{state}"
    if t.get("personal"):
        label = ("Reducere pentru un participant" if ro else "Скидка на одного участника") if data.get("vehicle") == "walk" else ("Reducere pentru un loc" if ro else "Скидка на одно место")
        text += f"\n{label} · {t['personal']}% · {t['total']} {t.get('currency') or 'MDL'} " + ("în total" if ro else "итого")
    channel = "failed"
    if data.get("chat"):
        try:
            await bot.send_message(chat_id=data["chat"], text=text, disable_web_page_preview=True)
            channel = "telegram"
        except Exception:
            pass
    if channel == "failed" and data.get("email"):
        try:
            await asyncio.to_thread(receipt_mail, data["email"], text)
            channel = "email"
        except KeyError:
            channel = "unconfigured"
        except Exception:
            pass
    await booking_rpc("delivery", attempt=data["attempt"], channel=channel)
    return True


def club_message(item):
    ro = item.get("lang") == "ro"
    if item.get("birthday"):
        msg = ("La mulți ani! Vă dorim sănătate, oameni dragi aproape și călătorii de neuitat!" if ro else
               "С днём рождения! Желаем здоровья, тёплых встреч и незабываемых путешествий!")
        if item.get("offer"):
            msg += ("\nReducerea de azi: " if ro else "\nВаша скидка сегодня: ") + str(item["offer"]) + "%"
        return "🎂 PILIGRIM MD\n" + msg
    title = ("S-au eliberat locuri. Rezervarea se face pe site." if ro else "Освободились места. Для бронирования подайте заявку на сайте.") if item["kind"] == "wait" else ("Noutăți din favorite" if ro else "Изменения в избранном")
    link = "https://piligrim-md.ratedabode64.chatgpt.site/?trip=" + str(item["trip"]) + "&lang=" + ("ro" if ro else "ru") + "&src=telegram"
    return f"PILIGRIM MD · {title}\n{item['title'][:230]}\n{item['date']} · {item['price']} {item['currency']}\n" + ("Locuri: " if ro else "Мест: ") + str(item["seats"]) + "\n" + link


async def booking_loop(bot):
    next_club = 0
    next_check = 0
    next_changes = 0
    while True:
        now = asyncio.get_running_loop().time()
        if now >= next_check:
            next_check = now + 300
            try:
                ready = all(os.getenv("SMTP_" + key) for key in ("USER", "PASSWORD", "HOST", "FROM"))
                await booking_rpc("heartbeat", version=os.getenv("RENDER_GIT_COMMIT") or "seats-v3", smtp_ready=ready)
            except Exception:
                logging.warning("Booking worker health update unavailable")
        try:
            sent = await deliver_booking(bot)
            delivered = await send_receipt(bot)
            if os.getenv("TRIP_CHANGE_ENABLED")=="1" and now>=next_changes:
                next_changes=now+30
                try: await run_due(trip_change_rpc,bot,change_email,limit=15,timeout=10)
                except Exception: logging.warning("Trip-change delivery pending; no personal data logged")
            if now >= next_club:
                next_club = now + 65
                item = await booking_rpc("alert")
                if item:
                    await bot.send_message(chat_id=item["chat"], text=club_message(item), disable_web_page_preview=True)
                    next_club = now + 3
            await asyncio.sleep(1 if sent or delivered else 6)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Не отправлять имена, телефоны, URL с токеном или ключи в логи.
            logger.warning("Не удалось обработать очередь бронирований (%s). Повтор через минуту.", type(exc).__name__)
            await asyncio.sleep(60)



_portal_task = None


async def portal_rpc(op, **payload):
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc(
            "piligrim_portal", {"op": op, "payload": payload}
        ).execute().data
    async with _booking_lock:
        return await asyncio.to_thread(run)


async def deliver_portal(bot):
    event = await portal_rpc("take")
    if not event:
        return False
    data, key = event["data"], event["id"]
    url = "https://piligrim-md.ratedabode64.chatgpt.site/admin"
    rows = []
    if event["kind"] == "profile" and data.get("staffTest") is True:
        try:
            expiry=datetime.fromisoformat(str(data.get("testExpires","")).replace("Z","+00:00"))
            if expiry.tzinfo is None or expiry<=datetime.now(timezone.utc):
                await portal_rpc("sent",event=key)
                return True
        except (ValueError,TypeError):
            await portal_rpc("sent",event=key)
            return True
        lines=["ТЕСТОВАЯ РЕГИСТРАЦИЯ PILIGRIM MD","Служебная проверка двух рабочих Telegram. Реального туриста и брони нет; в счётчик клиентов не входит.","ТЕСТ № "+key]
        rows.append([InlineKeyboardButton("Подтвердить ТЕСТ",callback_data="portal_approve_"+key)])
    elif event["kind"] == "profile":
        lines = [
            "Новая регистрация PILIGRIM MD",
            f"{data['first']} {data['last']}", data["phone"], data.get("email", ""),
            f"Связь · {data.get('contactMethod', 'phone')} {data.get('contactValue', '')}",
        ]
        rows.append([
            InlineKeyboardButton("Подтвердить", callback_data="portal_approve_" + key),
            InlineKeyboardButton("Отклонить", callback_data="portal_reject_" + key),
        ])
        url += "#members"
    else:
        lines = [
            "Предложение маршрута PILIGRIM MD", data["name"], data["phone"],
            data["country"], data["destination"], data.get("date", ""),
            f"Человек · {data['people']}", data.get("notes", ""),
        ]
        if data.get("budget") is not None:
            lines.append(f"Бюджет · {data['budget']} {data['currency']}")
        url += "#routeInbox"
    rows.append([InlineKeyboardButton("Открыть панель", url=url)])
    await bot.send_message(chat_id=ADMIN_ID, text="\n".join(filter(None, lines)),
                           reply_markup=InlineKeyboardMarkup(rows), disable_web_page_preview=True)
    await portal_rpc("sent", event=key)
    return True


async def portal_loop(bot):
    while True:
        try:
            sent = await deliver_portal(bot)
            await asyncio.sleep(2 if sent else 30)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Ошибка очереди сайта (%s)", type(exc).__name__)
            await asyncio.sleep(60)


async def portal_decision(update, context):
    query = update.callback_query
    if update.effective_user.id != ADMIN_ID or getattr(query.message, "chat_id", None) != ADMIN_ID:
        await query.answer("Нет доступа", show_alert=True)
        return
    _, op, event = query.data.split("_", 2)
    try:
        ok = await portal_rpc(op, event=event)
    except Exception:
        await query.answer("Проверьте статус на сайте.", show_alert=True)
        return
    is_test=str(getattr(query.message,"text","")).startswith("ТЕСТОВАЯ РЕГИСТРАЦИЯ PILIGRIM MD")
    result = ("ТЕСТ подтверждён; клиент не зарегистрирован" if is_test else "Профиль подтверждён") if op == "approve" else "Регистрация отклонена"
    if not ok:
        result = "Заявка уже обработана или заменена"
    await query.answer(result)
    await query.edit_message_text(result)



_news_task = None


async def growth(op, **payload):
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc("piligrim_growth", {"op": op, "payload": payload}).execute().data
    async with _booking_lock:
        return await asyncio.to_thread(run)


async def news_prompt(update, context):
    if update.effective_chat.type != "private" or update.effective_chat.id != update.effective_user.id:
        return
    lang = context.user_data.get("lang", "ru")
    ro = lang == "ro"
    text = ("🔔 Primește automat excursiile noi de la PILIGRIM MD, cu fotografie, program și preț. Alege toate destinațiile sau o destinație preferată. Te poți dezabona oricând cu butonul «Dezabonare»."
            if ro else "🔔 Получайте новые поездки PILIGRIM MD автоматически, с фото, программой и ценой. Выберите все направления или любимое направление. Отписаться можно в любой момент кнопкой «Отписаться».")
    buttons = [[InlineKeyboardButton("Toate destinațiile" if ro else "Все направления", callback_data=f"news_{lang}_all")]]
    try:
        def countries():
            return create_client(SUPABASE_URL, SUPABASE_KEY).table("trips").select("country").eq("is_published", True).execute().data or []
        rows = await asyncio.to_thread(countries)
        for c in sorted({(r.get("country") or "").strip() for r in rows})[:30]:
            if c and len(c.encode()) <= 50 and c != "all":
                buttons.append([InlineKeyboardButton(c, callback_data=f"news_{lang}_{c}")])
    except Exception:
        pass
    buttons.append([InlineKeyboardButton("Dezabonare" if ro else "Отписаться", callback_data=f"stopnews_{lang}")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons))


async def news_answer(update, context):
    q = update.callback_query
    if update.effective_chat.type != "private" or update.effective_chat.id != update.effective_user.id:
        await q.answer()
        return
    await q.answer()
    parts = q.data.split("_", 2)
    ro = parts[1] == "ro"
    try:
        if parts[0] == "stopnews":
            await growth("cancel", chat=update.effective_chat.id)
            result = "Dezabonare reușită." if ro else "Вы отписались от уведомлений."
        else:
            region = "" if parts[2] == "all" else parts[2]
            ok = await growth("subscribe", chat=update.effective_chat.id, lang=parts[1], region=region)
            if not ok:
                result = "Abonări suspendate." if ro else "Подписка временно приостановлена."
            else:
                result = ("Abonare activă · " if ro else "Подписка оформлена · ") + (region or ("toate destinațiile" if ro else "все направления")) + "\n" + ("Poți modifica sau opri abonamentul oricând." if ro else "Изменить или отключить подписку можно в любое время.")
        markup = None if parts[0] == "stopnews" or not ok else InlineKeyboardMarkup([[InlineKeyboardButton("Dezabonare" if ro else "Отписаться", callback_data=f"stopnews_{parts[1]}")]])
        await q.edit_message_text(result, reply_markup=markup)
    except Exception:
        await q.message.reply_text("Повторите позже / Încercați mai târziu.")


async def news_cancel(update, context):
    if update.effective_chat.type == "private":
        await growth("cancel", chat=update.effective_chat.id)
        await update.message.reply_text("Подписка отключена. / Abonamentul a fost oprit.")


async def new_trip_notice(bot, row):
    """Send the same photo and full original programme as the public catalogue.
    Only rows leased by the existing opt-in notification queue reach this function.
    """
    lang = "ro" if row.get("lang") == "ro" else "ru"
    ro = lang == "ro"
    trip_id = int(row["trip"])
    try:
        rows = await asyncio.to_thread(current_trips)
    except Exception:
        rows = await asyncio.to_thread(database_trips, False)
    trip = next((t for t in upcoming(rows, datetime.now(LOCAL_TZ).date())
                 if t["id"] == trip_id and (t.get("available_seats") or 0) > 0), None)
    if trip is None:
        # Publication might have been withdrawn while the queued item was leased.
        # Do not announce unavailable or unpublished trips.
        return False
    header, description = trip_card(trip, lang)
    header = ("🔔 Excursie nouă · PILIGRIM MD" if ro else "🔔 Новая поездка · PILIGRIM MD") + "\n\n" + header
    link = f"{SITE_BASE}/?trip={trip_id}&lang={lang}&src=telegram"
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("Detalii și înscriere" if ro else "Подробнее и запись", url=link)],
        [InlineKeyboardButton("Dezabonare" if ro else "Отписаться", callback_data="stopnews_" + lang)],
    ])
    # Bind the common photo renderer to this subscriber's private chat.
    message = SimpleNamespace(reply_photo=partial(bot.send_photo, chat_id=row["chat"]),
                              reply_text=partial(bot.send_message, chat_id=row["chat"]))
    caption = next(message_chunks(header, 1000))
    has_photo = await show_trip_photo(message, trip, caption)
    if not has_photo or caption != header:
        await telegram_send(message.reply_text, text=header, disable_web_page_preview=True)
    chunks = list(message_chunks(description)) or ["Detalii pe site." if ro else "Подробности на сайте."]
    for index, chunk in enumerate(chunks):
        await telegram_send(message.reply_text, text=chunk, disable_web_page_preview=True,
                            reply_markup=markup if index == len(chunks) - 1 else None)
    return True


async def deliver_news_row(bot, row):
    from telegram.error import Forbidden
    try:
        delivered = await new_trip_notice(bot, row)
    except Forbidden:
        # Telegram users who blocked or stopped the bot must not receive messages.
        await growth("cancel", chat=row["chat"])
        return False
    if delivered:
        await growth("ack", chat=row["chat"], trip=row["trip"])
        logger.info("New trip notification delivered: trip=%s", row["trip"])
    return delivered


async def news_loop(bot):
    from telegram.error import RetryAfter
    ready = False
    while True:
        try:
            if not ready:
                await growth("hello", username=bot.username)
                ready = True
            row = await growth("next")
            if not row:
                await asyncio.sleep(15)
                continue
            await deliver_news_row(bot, row)
            await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except RetryAfter as err:
            delay = err.retry_after
            await asyncio.sleep((delay.total_seconds() if hasattr(delay, "total_seconds") else delay) + 1)
        except Exception as exc:
            logger.warning("News queue unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(60)


async def configure_telegram_menu(bot):
    """Clear public command lists, keep owner-only commands, show a first-open description."""
    owner_commands = [
        BotCommand("admin", "Панель администратора"),
        BotCommand("start", "Главное меню"),
        BotCommand("ask", "Задать вопрос"),
        BotCommand("subscribe", "Уведомления о поездках"),
        BotCommand("unsubscribe", "Отключить уведомления"),
    ]
    descriptions = {
        "": "Добро пожаловать в PILIGRIM MD! 🌍 Желаем вам прекрасного дня и ярких путешествий. Нажмите «Старт», чтобы выбрать поездку или задать вопрос.",
        "ru": "Добро пожаловать в PILIGRIM MD! 🌍 Желаем вам прекрасного дня и ярких путешествий. Нажмите «Старт», чтобы выбрать поездку или задать вопрос.",
        "ro": "Bine ați venit la PILIGRIM MD! 🌍 Vă dorim o zi minunată și călătorii frumoase. Apăsați «Start» pentru excursii și întrebări.",
        "en": "Welcome to PILIGRIM MD! 🌍 Wishing you a wonderful day and memorable travels. Press Start to browse trips or ask a question.",
    }
    for language_code in descriptions:
        for scope in (BotCommandScopeDefault(), BotCommandScopeAllPrivateChats()):
            await bot.delete_my_commands(scope=scope, language_code=language_code)
        await bot.set_my_commands(owner_commands, scope=BotCommandScopeChat(ADMIN_ID), language_code=language_code)
        await bot.set_my_description(descriptions[language_code], language_code=language_code)
    # Telegram has no hidden MenuButton type; with an empty public command list
    # supported clients hide the native menu (or show their own empty control).
    await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    await bot.set_chat_menu_button(chat_id=ADMIN_ID, menu_button=MenuButtonCommands())
    public_commands = await bot.get_my_commands(scope=BotCommandScopeDefault())
    owner_visible = await bot.get_my_commands(scope=BotCommandScopeChat(ADMIN_ID))
    logger.info("Telegram menu configured: public commands=%d, owner commands=%d", len(public_commands), len(owner_visible))


# Separate prospective operator queue. Owner notifications and original callbacks
# are unchanged. The operator gate uses the authoritative Site R2 grant every time.
STAFF_GATE_URL = "https://piligrim-md.ratedabode64.chatgpt.site/api/internal/staff-bot-status"
_staff_task = None
_draft_notice_task = None


async def staff_gate(binding=False,drafts=False):
    secret = os.getenv("STAFF_BOT_AUTH_SECRET", "")
    if (drafts and os.getenv("STAFF_TRIP_DRAFT_ENABLED")!="1") or os.getenv("STAFF_BINDING_ENABLED" if binding else "STAFF_BOT_ENABLED") != "1" or not re.fullmatch(r"[0-9a-f]{64}", secret):
        return False

    def run():
        request = Request(STAFF_GATE_URL, method="POST", data=b"",
                          headers={"X-Piligrim-Staff-Bot": secret, "Accept": "application/json"})
        with build_opener(NoRedirect()).open(request, timeout=5) as response:
            if response.status != 200:
                return False
            raw = response.read(4097)
            if len(raw) > 4096:
                return False
            data = json.loads(raw)
            return isinstance(data, dict) and data.get("operatorAllowed") is True and (not binding or data.get("bindingEnabled") is True) and (not drafts or data.get("tripDraftEnabled") is True)

    try:
        return await asyncio.to_thread(run)
    except Exception:
        # Missing site gate, network error, malformed response: deny. No secret/PII logs.
        return False


async def draft_notice_rpc(op, **payload):
    secret = os.getenv("STAFF_BOT_AUTH_SECRET", "")
    if os.getenv("STAFF_TRIP_DRAFT_ENABLED") != "1" or not re.fullmatch(r"[0-9a-f]{64}", secret):
        return None
    if op not in ("claim", "finish"):
        raise ValueError("invalid draft notice operation")

    def run():
        req = Request(SITE_BASE + "/api/internal/staff-draft-notice",
                      data=json.dumps({"op": op, **payload}).encode(),
                      method="POST", headers={"X-Piligrim-Staff-Bot": secret,
                                              "Content-Type": "application/json"})
        with build_opener(NoRedirect()).open(req, timeout=8) as response:
            return json.loads(response.read(4096))
    return await asyncio.to_thread(run)


async def deliver_draft_notice(bot):
    item = await draft_notice_rpc("claim")
    if not isinstance(item, dict):
        return False
    trip_id, lease = item.get("id"), item.get("lease")
    if type(trip_id) is not int or trip_id <= 0 or not isinstance(lease, str) or not re.fullmatch(r"[a-f0-9-]{36}", lease):
        raise ValueError("invalid draft notice")
    title = str(item.get("title") or "Поездка")[:180]
    date = str(item.get("date") or "")[:10]
    price = str(item.get("price") or "0")[:30]
    currency = item.get("currency") if item.get("currency") in ("MDL", "EUR", "USD", "RON") else ""
    finalized = item.get("published") is True or item.get("archived") is True
    status = "На момент отправки поездка уже опубликована." if item.get("published") is True else "На момент отправки поездка в корзине." if item.get("archived") is True else "Нужно решить вопрос аванса. Поездка пока скрыта."
    caption = f"Новый черновик PILIGRIM MD №{trip_id}\n{title}\nДата: {date}\nСтоимость: {price} {currency}\n{status}"
    try:
        await bot.send_message(chat_id=ADMIN_ID, text=caption,
                               reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть кабинет" if finalized else "Утвердить условия аванса", url=f"{SITE_BASE}/admin" if finalized else f"{SITE_BASE}/admin?advance={trip_id}")]]),
                               disable_notification=False, disable_web_page_preview=True, protect_content=True)
    except Exception:
        await draft_notice_rpc("finish", id=trip_id, lease=lease, delivered=False)
        raise
    await draft_notice_rpc("finish", id=trip_id, lease=lease, delivered=True)
    return True


async def owner_event_rpc(op, **payload):
    secret = os.getenv("STAFF_BOT_AUTH_SECRET", "")
    if os.getenv("STAFF_TRIP_DRAFT_ENABLED") != "1" or not re.fullmatch(r"[0-9a-f]{64}", secret):
        return None
    if op not in ("claim", "finish"):
        raise ValueError("invalid owner event operation")

    def run():
        req = Request(SITE_BASE + "/api/internal/staff-owner-event",
                      data=json.dumps({"op": op, **payload}).encode(),
                      method="POST", headers={"X-Piligrim-Staff-Bot": secret,
                                              "Content-Type": "application/json"})
        with build_opener(NoRedirect()).open(req, timeout=8) as response:
            return json.loads(response.read(4096))
    return await asyncio.to_thread(run)


async def deliver_owner_event(bot):
    row = await owner_event_rpc("claim")
    if not isinstance(row, dict):
        return False
    event, lease, trip_id, kind = (row.get(k) for k in ("event", "lease", "tripId", "kind"))
    labels = {
        "published": "Поездка опубликована", "hidden": "Поездка снята с публикации",
        "updated": "Изменены данные поездки", "archived": "Поездка перенесена в корзину",
        "restored": "Поездка восстановлена", "run_closed": "Операционный учёт поездки закрыт",
        "run_opened": "Операционный учёт поездки открыт", "accounting_closed": "Финансовый учёт поездки закрыт",
        "advance_set": "Утверждены условия аванса",
    }
    if (not isinstance(event, str) or not re.fullmatch(r"[0-9]{13}-[a-f0-9-]{36}", event)
            or not isinstance(lease, str) or not re.fullmatch(r"[a-f0-9-]{36}", lease)
            or type(trip_id) is not int or trip_id <= 0 or kind not in labels):
        raise ValueError("invalid owner event")
    actor = row.get("actor") if row.get("actor") in ("Сергей Иванович", "Ирина Мироник", "Редактор") else "Администрация"
    title = str(row.get("title") or "Поездка")[:180]
    date = str(row.get("date") or "")[:10]
    lines = [f"PILIGRIM MD · {labels[kind]}", f"Поездка №{trip_id}: {title}", f"Дата: {date}", f"Действие: {actor}"]
    if kind == "advance_set" and type(row.get("advance")) is int and row["advance"] >= 0:
        currency = row.get("advanceCurrency", "")
        if currency in ("MDL", "EUR", "USD", "RON"):
            lines.append("Без аванса" if row["advance"] == 0 else f"Аванс: {Decimal(row['advance']) / 100:.2f} {currency}")
    buttons = [[InlineKeyboardButton("Открыть рабочий кабинет", url=f"{SITE_BASE}/admin")]]
    if kind == "published":
        buttons.append([InlineKeyboardButton("Посмотреть поездку", url=f"{SITE_BASE}/?trip={trip_id}&lang=ru")])
    try:
        await bot.send_message(chat_id=ADMIN_ID, text="\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons),
                               disable_notification=False, disable_web_page_preview=True, protect_content=True)
    except Exception:
        await owner_event_rpc("finish", event=event, lease=lease, delivered=False)
        raise
    await owner_event_rpc("finish", event=event, lease=lease, delivered=True)
    logger.info("Owner operations notice delivered: trip=%s kind=%s", trip_id, kind)
    return True


async def draft_notice_loop(bot):
    while True:
        try:
            sent = await deliver_draft_notice(bot)
            event_sent = await deliver_owner_event(bot)
            await asyncio.sleep(2 if sent or event_sent else 15)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Draft notification unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(60)


async def staff_rpc(op, **payload):
    # Only this explicitly enumerated RPC surface is ever used.
    if op not in ("claim", "authorize", "finish", "booking_confirm", "portal_approve"):
        raise ValueError("invalid staff operation")

    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc(
            "piligrim_staff_telegram", {"op": op, "payload": {**payload, "ownerChat": ADMIN_ID}}
        ).execute().data

    async with _booking_lock:
        return await asyncio.to_thread(run)


async def staff_bind_claim(token,chat):
    # Binding can be completed while the independent notice queue is paused.
    if not re.fullmatch(r"[0-9a-f]{48}",token) or type(chat) is not int or chat<=0 or chat==ADMIN_ID:
        return None
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client=create_client(SUPABASE_URL,SUPABASE_KEY)
        return _booking_client.rpc("piligrim_staff_binding",{"op":"claim","payload":{"token":token,"chat":chat,"ownerChat":ADMIN_ID}}).execute().data
    async with _booking_lock:
        return await asyncio.to_thread(run)


async def staff_bind_resume(chat):
    # Renew only a prior site-issued and already claimed challenge for this exact linked private chat.
    if type(chat) is not int or chat<=0 or chat==ADMIN_ID:
        return None
    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client=create_client(SUPABASE_URL,SUPABASE_KEY)
        return _booking_client.rpc("piligrim_staff_resume",{"payload":{"chat":chat,"ownerChat":ADMIN_ID}}).execute().data
    async with _booking_lock:
        return await asyncio.to_thread(run)


async def staff_bind_start(update,context):
    chat=getattr(update,"effective_chat",None)
    user=getattr(update,"effective_user",None)
    msg=getattr(update,"message",None)
    chat_id=getattr(chat,"id",None)
    if getattr(chat,"type",None)!="private" or type(chat_id) is not int or chat_id<=0 or chat_id==ADMIN_ID or getattr(user,"id",None)!=chat_id or getattr(msg,"chat_id",None)!=chat_id:
        return
    token=context.args[0][6:] if len(context.args)==1 else ""
    resume=token=="resume"
    if not resume and not re.fullmatch(r"[a-f0-9]{48}",token):
        await msg.reply_text("Ссылка недействительна. Создайте новую в рабочем кабинете.",protect_content=True)
        return
    try:
        if not await staff_gate(binding=True):
            result=None
        else:
            result=await staff_bind_resume(chat_id) if resume else await staff_bind_claim(token,chat_id)
        code=result.get("code","") if isinstance(result,dict) else ""
        if re.fullmatch(r"[0-9a-f]{8}",code) and await staff_gate(binding=True):
            # The code is in the URL fragment, not a query parameter. The authenticated operator
            # must still complete the existing server-side second proof; a forwarded link cannot grant rights.
            confirm_url="https://piligrim-md.ratedabode64.chatgpt.site/admin#staff-code="+code
            await msg.reply_text("Нажмите кнопку, чтобы подтвердить подключение в вашем рабочем кабинете PILIGRIM MD. Если Telegram открыл встроенный браузер, выберите «Открыть в браузере» и используйте аккаунт Ирины. Резервный код: "+code+
                                 ". Не передавайте ссылку или код другим людям.",protect_content=True,
                                 reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Подтвердить подключение",url=confirm_url)]]))
            return
    except Exception:
        pass # No token, code, chat or user information in logs.
    await msg.reply_text("Не удалось подтвердить связь. Убедитесь, что это ваш связанный Telegram; создайте новую ссылку в рабочем кабинете.",protect_content=True)


def staff_private_chat(update):
    query = getattr(update, "callback_query", None)
    chat = getattr(update, "effective_chat", None)
    user = getattr(query, "from_user", None)
    message = getattr(query, "message", None)
    chat_id = getattr(chat, "id", None)
    if (getattr(chat, "type", None) != "private" or not isinstance(chat_id, int) or
            chat_id <= 0 or chat_id == ADMIN_ID or getattr(user, "id", None) != chat_id or
            getattr(message, "chat_id", None) != chat_id):
        return None
    return chat_id


def staff_notice(item):
    kind, ref = item.get("kind"), str(item.get("ref", ""))
    if kind == "booking" and re.fullmatch(r"[1-9][0-9]{0,18}", ref):
        title = str(item.get("title") or "Поездка")[:180]
        date = str(item.get("date") or "")[:10]
        seats = item.get("passengers")
        text = f"Новая заявка PILIGRIM MD №{ref}\n{title}\n{date}"
        if type(seats) is int and 1 <= seats <= 999:
            text += f"\nЧеловек: {seats}"
        callback = f"staff_book_confirm_{ref}" if item.get("status") == "new" and item.get("actionable") is True else None
        url = BOOKING_PANEL
    elif kind in ("profile", "route") and re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", ref):
        text = ("ТЕСТОВАЯ РЕГИСТРАЦИЯ PILIGRIM MD · ТЕСТ № "+ref if item.get("test") is True else "Новая регистрация PILIGRIM MD" if kind == "profile" else
                "Новое предложение маршрута PILIGRIM MD")
        callback = f"staff_portal_approve_{ref}" if kind == "profile" and item.get("status") == "pending" and item.get("actionable") is True else None
        url = "https://piligrim-md.ratedabode64.chatgpt.site/admin" + ("#members" if kind == "profile" else "#routeInbox")
    else:
        raise ValueError("invalid staff notice")
    text += "\nПодробности доступны только в защищённом рабочем кабинете."
    if item.get("status") in ("confirmed", "approved", "test_approved"):
        text += "\nУже подтверждено."
    elif item.get("status") in ("cancelled", "rejected"):
        text += "\nЗаявка уже обработана. Смотрите статус в кабинете."
    rows = []
    if callback:
        rows.append([InlineKeyboardButton("Подтвердить ТЕСТ" if item.get("test") is True else "Подтвердить", callback_data=callback)])
    rows.append([InlineKeyboardButton("Открыть рабочий кабинет", url=url)])
    return text, InlineKeyboardMarkup(rows)


async def deliver_staff_notice(bot):
    if not await staff_gate():
        return False
    item = await staff_rpc("claim")
    if not isinstance(item, dict):
        return False
    chat = item.get("chat")
    if type(chat) is not int or chat <= 0 or chat == ADMIN_ID:
        return False
    # Revocation/rebinding may occur while a record is leased. Fresh checks
    # immediately before transmission, never cached authorization.
    if not await staff_gate() or await staff_rpc("authorize", chat=chat) is not True:
        return False
    text, keyboard = staff_notice(item)
    try:
        await bot.send_message(chat_id=chat, text=text, reply_markup=keyboard,
                               disable_web_page_preview=True, protect_content=True)
    except Exception:
        # Independent operator outbox; owner notices are never blocked or retried here.
        if await staff_gate():
            await staff_rpc("finish", chat=chat, kind=item["kind"], ref=item["ref"],
                            lease=item["lease"], delivered=False)
        raise
    if await staff_gate():
        await staff_rpc("finish", chat=chat, kind=item["kind"], ref=item["ref"],
                        lease=item["lease"], delivered=True)
    return True


async def staff_notice_loop(bot):
    while True:
        try:
            sent = await deliver_staff_notice(bot)
            await asyncio.sleep(2 if sent else 15)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Staff notification unavailable (%s)", type(exc).__name__)
            await asyncio.sleep(60)


async def staff_decision(update, context):
    query = update.callback_query
    chat = staff_private_chat(update)
    if chat is None:
        await query.answer("Доступ запрещён.", show_alert=True)
        return
    data = getattr(query, "data", "") or ""
    booking = re.fullmatch(r"staff_book_confirm_([1-9][0-9]{0,18})", data)
    registration = re.fullmatch(r"staff_portal_approve_([a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})", data)
    if not booking and not registration:
        await query.answer("Действие недоступно.", show_alert=True)
        return
    # The SQL action independently validates the same currently linked operator
    # and claimed event. No cancellation/rejection/edits can route here.
    try:
        if not await staff_gate() or await staff_rpc("authorize", chat=chat) is not True or not await staff_gate():
            await query.answer("Доступ недоступен или отозван.", show_alert=True)
            return
        if booking:
            result = await staff_rpc("booking_confirm", chat=chat, id=int(booking.group(1)))
            if isinstance(result, dict) and result.get("status") == "confirmed":
                message = "Заявка подтверждена." if result.get("changed") else "Заявка уже подтверждена."
            elif result == "depositRequired" or isinstance(result, dict) and result.get("error") == "depositRequired":
                await query.answer("Сначала учтите фактически внесённый аванс в кабинете сайта.", show_alert=True)
                return
            else:
                await query.answer("Не подтверждено. Проверьте текущий статус в кабинете.", show_alert=True)
                return
        else:
            result = await staff_rpc("portal_approve", chat=chat, event=registration.group(1))
            if result is not True:
                await query.answer("Заявка уже обработана или недоступна. Проверьте кабинет.", show_alert=True)
                return
            message = "ТЕСТ подтверждён; клиент не зарегистрирован." if str(getattr(query.message,"text","")).startswith("ТЕСТОВАЯ РЕГИСТРАЦИЯ PILIGRIM MD") else "Регистрация подтверждена."
        await query.answer(message)
        await query.edit_message_text(message, reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("Открыть рабочий кабинет", url=BOOKING_PANEL if booking else
                                  "https://piligrim-md.ratedabode64.chatgpt.site/admin#members")]
        ]), disable_web_page_preview=True)
    except Exception:
        await query.answer("Не удалось проверить статус. Откройте защищённый кабинет сайта.", show_alert=True)


# Tourist reminders are a separate bounded due job, not periodic keepalive.
# No new polling process, no messages unless both the scoped trigger and paused SQL
# configuration have been explicitly enabled.
_reminder_application = None
_reminder_loop = None
_reminder_lock = None
REMINDER_MAX_BATCH = 100

_REMINDER_TEXT = {
    "ru": {
        "heading": "PILIGRIM MD · Напоминаем о завтрашней поездке",
        "date": "Дата", "time": "Отправление (время Кишинёва)", "meeting": "Место сбора",
        "arrival": "Просим прибыть за 15 минут", "punctual": "Отправление состоится строго в указанное время. Если транспорт уже отправился, присоединиться не получится.",
        "cabinet": "Ваш подтверждённый билет и актуальные условия — в личном кабинете:"
    },
    "ro": {
        "heading": "PILIGRIM MD · Vă reamintim de excursia de mâine",
        "date": "Data", "time": "Plecarea (ora Chișinăului)", "meeting": "Locul întâlnirii",
        "arrival": "Vă rugăm să ajungeți cu 15 minute înainte", "punctual": "Plecarea are loc strict la ora indicată. Dacă mijlocul de transport a plecat deja, nu vă mai puteți alătura excursiei.",
        "cabinet": "Biletul confirmat și condițiile actuale se află în contul dvs.:"
    },
    "en": {
        "heading": "PILIGRIM MD · Reminder about tomorrow’s trip",
        "date": "Date", "time": "Departure (Chișinău time)", "meeting": "Meeting point",
        "arrival": "Please arrive 15 minutes early", "punctual": "Departure will take place exactly at the stated time. If the vehicle has already departed, you will not be able to join the trip.",
        "cabinet": "Your confirmed ticket and current trip details are in your account:"
    }
}


def reminder_message(item, trip):
    # Never reconstruct a meeting point from the description, photos or prices.
    # Published catalogue contains an owner-entered structured meeting field.
    if not isinstance(item, dict) or not isinstance(trip, dict):
        return None
    if (item.get("tripId") != trip.get("id") or item.get("date") != trip.get("departure_date")
            or item.get("titleRu") != trip.get("title_ru") or trip.get("is_published") is False
            or item.get("channel") != "telegram" or item.get("language") not in _REMINDER_TEXT):
        return None
    meeting = (trip.get("extra") or {}).get("meeting") if isinstance(trip.get("extra"), dict) else None
    if not isinstance(meeting, str) or not meeting.strip() or len(meeting) > 500:
        return None
    # Do not accidentally include financial information from malformed fields.
    if re.search(r"(?:\b\d+(?:[.,]\d+)?\s*(?:MDL|EUR|RON|USD|лей|леев|евро)\b|\b(?:цена|оплата|price|preț|plată)\b)", meeting, flags=re.I):
        return None
    if any(ord(c) < 32 and c not in "\t\n\r" for c in meeting):
        return None
    meeting = " ".join(meeting.split())
    # An explicit placeholder is not an authoritative meeting point.
    if re.fullmatch(r"(?i)[\s.\-–—?]*(?:tbd|tba|to be announced|to be confirmed|unknown|уточняется|будет сообщено|не указано|неизвестно|se va anunța|de confirmat|necunoscut)[\s.\-–—?]*", meeting):
        return None
    try:
        departure_date = datetime.strptime(item["date"], "%Y-%m-%d").date()
        sql_time = datetime.strptime(str(item["time"]), "%H:%M:%S").time() if len(str(item["time"])) == 8 else datetime.strptime(str(item["time"]), "%H:%M").time()
        public_time_raw = str(trip.get("departure_time") or "")
        public_time = datetime.strptime(public_time_raw, "%H:%M:%S").time() if len(public_time_raw) == 8 else datetime.strptime(public_time_raw, "%H:%M").time()
    except (ValueError, TypeError, KeyError):
        return None
    if sql_time != public_time:
        return None
    if item["language"] == "ro" and item.get("title") != trip.get("title_ro"):
        return None
    title = item.get("title")
    if item["language"] == "en":
        # EN only if already explicitly stored by the booking source, not inferred.
        title = trip.get("extra", {}).get("title_en") or title
    if not isinstance(title, str) or not title.strip() or len(title) > 180:
        return None
    if re.search(r"\b\d+(?:[.,]\d+)?\s*(?:MDL|EUR|RON|USD|лей|леев|евро)\b", title, flags=re.I):
        return None
    title = " ".join(title.split())
    fmt = lambda t: t.strftime("%H:%M:%S" if t.second else "%H:%M")
    arrival = datetime.combine(departure_date, sql_time) - timedelta(minutes=15)
    arrival_text = fmt(arrival.time())
    if arrival.date() != departure_date:
        arrival_text = arrival.date().strftime("%d.%m.%Y") + " " + arrival_text
    labels = _REMINDER_TEXT[item["language"]]
    return "\n".join([
        labels["heading"], title,
        labels["date"] + ": " + departure_date.strftime("%d.%m.%Y"),
        labels["time"] + ": " + fmt(sql_time),
        labels["meeting"] + ": " + meeting,
        labels["arrival"] + " (" + arrival_text + ").",
        labels["punctual"], labels["cabinet"],
        "https://piligrim-md.ratedabode64.chatgpt.site/?profile=1"
    ])


async def tourist_reminder_rpc(op, **payload):
    if op not in ("claim", "reserve", "release", "finish", "status"):
        raise ValueError("invalid reminder operation")

    def run():
        global _booking_client
        if _booking_client is None:
            _booking_client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return _booking_client.rpc(
            "piligrim_tourist_reminder", {"op": op, "payload": payload}
        ).execute().data

    async with _booking_lock:
        return await asyncio.to_thread(run)


async def run_tourist_reminder_batch(bot):
    counts = {"delivered": 0, "unknown": 0, "missingDetails": 0, "skipped": 0}
    if os.getenv("TOURIST_REMINDERS_ENABLED") != "1" or _reminder_lock is None:
        return {**counts, "disabled": True}
    if _reminder_lock.locked():
        return {**counts, "busy": True}
    async with _reminder_lock:
        # Obtain current exact published information; never use fallback DB catalogue.
        try:
            catalogue = await asyncio.to_thread(current_trips)
            if not isinstance(catalogue, list):
                raise ValueError("invalid catalogue")
            keyed = {}
            duplicates = set()
            for trip in catalogue:
                if isinstance(trip, dict) and type(trip.get("id")) is int:
                    if trip["id"] in keyed:
                        duplicates.add(trip["id"])
                    keyed[trip["id"]] = trip
            for tid in duplicates:
                keyed.pop(tid, None)
        except Exception:
            return {**counts, "catalogueUnavailable": True}
        deadline = asyncio.get_running_loop().time() + 75
        for _ in range(REMINDER_MAX_BATCH):
            if asyncio.get_running_loop().time() >= deadline:
                counts["batchLimitReached"] = True
                break
            # Do not claim rows once feature is deactivated during a run.
            if os.getenv("TOURIST_REMINDERS_ENABLED") != "1":
                break
            item = await tourist_reminder_rpc("claim")
            if item is None:
                break
            if not isinstance(item, dict):
                return {**counts, "invalidResponse": True}
            bid, lease, chat = item.get("bookingId"), item.get("lease"), item.get("chat")
            if type(bid) is not int or bid <= 0 or not isinstance(lease, str) or not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", lease):
                return {**counts, "invalidResponse": True}
            text = reminder_message(item, keyed.get(item.get("tripId")))
            if text is None or type(chat) is not int or chat <= 0:
                counts["missingDetails"] += 1
                await tourist_reminder_rpc("release", bookingId=bid, lease=lease, reason="missing_meeting")
                continue
            # Re-read the exact structured point immediately before reserving. The
            # initial catalogue can become stale during a large batch. Fail closed
            # when the refresh fails, there are duplicates or any text changed.
            try:
                refreshed = await asyncio.to_thread(current_trips)
                matching = [t for t in refreshed if isinstance(t, dict) and t.get("id") == item.get("tripId")] if isinstance(refreshed, list) else []
                latest = reminder_message(item, matching[0]) if len(matching) == 1 else None
            except Exception:
                await tourist_reminder_rpc("release", bookingId=bid, lease=lease)
                return {**counts, "catalogueUnavailable": True}
            if latest is None or latest != text:
                counts["missingDetails"] += 1
                await tourist_reminder_rpc("release", bookingId=bid, lease=lease, reason="missing_meeting")
                continue
            # Atomic irreversible reservation AND final reauthorization. A lost
            # reserve response must NEVER cause sending; unknown remains terminal.
            if os.getenv("TOURIST_REMINDERS_ENABLED") != "1":
                await tourist_reminder_rpc("release", bookingId=bid, lease=lease)
                break
            try:
                result = await tourist_reminder_rpc("reserve", **item, meetingVerified=True)
            except Exception:
                counts["unknown"] += 1
                continue
            if not isinstance(result, dict) or result.get("reserved") is not True or any(result.get(k) != item.get(k) for k in ("bookingId","tripId","date","time","titleRu","title","language","channel","chat","lease")):
                counts["skipped"] += 1
                continue
            # Do not use any fallback channel or auto retry even on network exception:
            # Telegram may have accepted an apparently failed request.
            outcome = "unknown"
            try:
                if os.getenv("TOURIST_REMINDERS_ENABLED") == "1":
                    await asyncio.wait_for(bot.send_message(chat_id=chat,text=text,
                        disable_web_page_preview=True,protect_content=True),timeout=15)
                    outcome = "delivered"
            except Exception:
                pass
            counts[outcome] += 1
            try:
                await tourist_reminder_rpc("finish", bookingId=bid, lease=lease, outcome=outcome)
            except Exception:
                # Terminal reservation remains; no resend on ack failure.
                pass
        else:
            counts["batchLimitReached"] = True
        try:
            status = await tourist_reminder_rpc("status")
            if isinstance(status, dict):
                counts["status"] = {k:v for k,v in status.items() if k in ("due","eligible","missingData","missingMeeting","delivered","uncertain") and type(v) is int and v >= 0}
            elif status is None:
                counts["databasePausedOrOutsideWindow"] = True
        except Exception:
            pass
        return counts


def tourist_reminder_trigger():
    """The one bounded scheduled job endpoint; no credentials in logs or response."""
    secret = os.getenv("TOURIST_REMINDER_TRIGGER_SECRET", "")
    supplied = flask_request.headers.get("X-Piligrim-Reminder-Trigger", "")
    if not re.fullmatch(r"[0-9a-f]{64}", secret) or not re.fullmatch(r"[0-9a-f]{64}", supplied) or not hmac.compare_digest(secret, supplied):
        return {"error":"forbidden"},403,{"Cache-Control":"no-store"}
    if os.getenv("TOURIST_REMINDERS_ENABLED") != "1":
        return {"disabled":True},503,{"Cache-Control":"no-store"}
    if _reminder_loop is None or _reminder_application is None or not _reminder_loop.is_running():
        return {"error":"notReady"},503,{"Cache-Control":"no-store"}
    try:
        future = asyncio.run_coroutine_threadsafe(run_tourist_reminder_batch(_reminder_application.bot),_reminder_loop)
        result = future.result(timeout=95)
        if result.get("catalogueUnavailable") or result.get("invalidResponse"):
            return result,503,{"Cache-Control":"no-store"}
        return result,200,{"Cache-Control":"no-store"}
    except concurrent.futures.TimeoutError:
        # Actual job continues, DB at-most-once reservation protects next schedule.
        return {"accepted":True},202,{"Cache-Control":"no-store"}
    except Exception:
        return {"error":"jobUnavailable"},503,{"Cache-Control":"no-store"}


web.add_url_rule("/internal/tourist-reminders/run", "tourist_reminder_trigger", tourist_reminder_trigger, methods=["POST"])

async def booking_start(application):
    global _change_loop, _change_bot
    _change_loop=asyncio.get_running_loop();_change_bot=application.bot
    global _booking_task, _booking_lock, _portal_task, _news_task, _staff_task, _draft_notice_task
    global _reminder_application, _reminder_loop, _reminder_lock
    _booking_lock = asyncio.Lock()
    _reminder_application = application
    _reminder_loop = asyncio.get_running_loop()
    _reminder_lock = asyncio.Lock()
    _news_task = asyncio.create_task(news_loop(application.bot))
    _portal_task = asyncio.create_task(portal_loop(application.bot))
    _booking_task = asyncio.create_task(booking_loop(application.bot))
    if os.getenv("STAFF_BOT_ENABLED") == "1":
        _staff_task = asyncio.create_task(staff_notice_loop(application.bot))
    if os.getenv("STAFF_TRIP_DRAFT_ENABLED") == "1":
        _draft_notice_task = asyncio.create_task(draft_notice_loop(application.bot))
    try:
        await configure_telegram_menu(application.bot)
    except Exception as exc:
        logger.warning("Telegram menu configuration failed (%s); existing bot functions remain active", type(exc).__name__)


async def booking_stop(application):
    global _reminder_application, _reminder_loop
    _reminder_application = None
    _reminder_loop = None
    if _draft_notice_task:
        _draft_notice_task.cancel()
        await asyncio.gather(_draft_notice_task, return_exceptions=True)
    if _staff_task:
        _staff_task.cancel()
        await asyncio.gather(_staff_task, return_exceptions=True)
    if _news_task:
        _news_task.cancel()
        await asyncio.gather(_news_task, return_exceptions=True)
    if _portal_task:
        _portal_task.cancel()
        await asyncio.gather(_portal_task, return_exceptions=True)
    if _booking_task:
        _booking_task.cancel()
        await asyncio.gather(_booking_task, return_exceptions=True)


async def booking_decision(update, context):
    query = update.callback_query
    if query.from_user.id != ADMIN_ID or getattr(query.message, "chat_id", None) != ADMIN_ID:
        await query.answer("Доступ запрещён.", show_alert=True)
        return
    _, action, number = query.data.split("_")
    await query.answer()
    try:
        result = await booking_rpc(action, id=int(number))
    except Exception:
        await query.message.reply_text("Не удалось проверить статус. Проверьте заявку в панели сайта.")
        return
    if not isinstance(result, dict) or "status" not in result:
        text = {
            "seats": "Недостаточно мест. Заявка осталась на рассмотрении.",
            "closed": "Поездка скрыта или уже началась.",
            "changed": "Условия поездки изменились. Согласуйте с клиентом новую заявку.",
            "missing": "Заявка не найдена.",
        }.get(str(result), "Проверьте заявку в панели сайта.")
        await query.message.reply_text(text)
        return
    status = {
        "confirmed": "✅ Подтверждена",
        "rejected": "❌ Отклонена",
        "cancelled": "Отменена",
    }.get(result["status"], "Проверьте в панели")
    prefix = "" if result.get("changed") else "Уже обработана. "
    await query.edit_message_text(
        text=f"{query.message.text}\n\n{prefix}{status}",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Открыть заявки", url=BOOKING_PANEL)]]),
        disable_web_page_preview=True,
    )


# -------------------- ЗАПУСК --------------------
def main():
    Thread(target=run_web, daemon=True).start()
    application = (Application.builder().token(TOKEN)
                   .post_init(booking_start).post_shutdown(booking_stop).build())
    application.add_handler(CallbackQueryHandler(portal_decision, pattern=r"^portal_(approve|reject)_[a-f0-9-]{36}$"))
    application.add_handler(CallbackQueryHandler(booking_decision, pattern=r"^book_(confirm|reject)_\d+$"))
    application.add_handler(CallbackQueryHandler(staff_decision, pattern=r"^staff_(book_confirm_[1-9][0-9]{0,18}|portal_approve_[a-f0-9-]{36})$"))
    application.add_handler(CommandHandler("subscribe", news_prompt))
    application.add_handler(CommandHandler("unsubscribe", news_cancel))
    application.add_handler(CallbackQueryHandler(news_answer, pattern=r"^(news_(ru|ro)_.+|stopnews_(ru|ro))$"))
    application.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, greet_on_first_interaction), group=-1)
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("ask", ask_command))
    application.add_handler(CommandHandler("admin", admin_panel))
    application.add_handler(CallbackQueryHandler(show_company_contact, pattern=r"^show_company_contact$"))
    application.add_handler(CallbackQueryHandler(handle_rating_and_moderation, pattern=r"^(rating_[1-5]|moderate_(approve|reject)_\d+)$"))
    application.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    application.add_handler(MessageHandler(filters.VIDEO, handle_video))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    logger.info("PILIGRIM MD bot is starting; public website assistant enabled (RU/RO/EN).")
    application.run_polling(drop_pending_updates=False, allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()

