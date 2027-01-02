"""Telegram tourist authentication. Off by default; no staff privilege or account linking."""
import asyncio
import json
import os
import re
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

CALLBACK = "https://piligrim-md.ratedabode64.chatgpt.site/api/telegram-auth/callback"
STATE = re.compile(r"[a-f0-9]{48}")
SECRET = re.compile(r"[a-f0-9]{64}")
CODE = re.compile(r"[0-9]{8}")

MESSAGES = {
    "ru": "Ваш код входа на сайт PILIGRIM MD: {code}.\nВведите его только в том окне сайта, где вы лично начали вход. Никому не передавайте код. Срок действия — до 5 минут.",
    "ro": "Codul dvs. de autentificare pe site-ul PILIGRIM MD: {code}.\nIntroduceți-l numai în fereastra site-ului în care ați inițiat autentificarea. Nu comunicați codul nimănui. Valabil cel mult 5 minute.",
    "en": "Your PILIGRIM MD website sign-in code: {code}.\nEnter it only in the website window where you personally started signing in. Never share the code. Valid for up to 5 minutes.",
}
ERROR = {
    "ru": "Не удалось подтвердить вход. Начните заново на сайте PILIGRIM MD.",
    "ro": "Autentificarea nu a putut fi confirmată. Încercați din nou pe site-ul PILIGRIM MD.",
    "en": "Could not confirm sign-in. Start again on the PILIGRIM MD website.",
}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def get_code(state, chat, secret):
    req = Request(CALLBACK, method="POST",
                  data=json.dumps({"state": state, "sub": str(chat), "chat": str(chat), "private": True}).encode(),
                  headers={"Content-Type":"application/json", "Accept":"application/json",
                           "X-Piligrim-Telegram-Callback":secret})
    with build_opener(NoRedirect()).open(req, timeout=5) as response:
        if response.status != 200:
            return None
        raw = response.read(1501)
        if len(raw) > 1500:
            return None
        result = json.loads(raw)
    if not isinstance(result, dict):
        return None
    code, expires, lang = result.get("code"), result.get("expires"), result.get("lang")
    now = int(time.time()*1000)
    if not isinstance(code, str) or not CODE.fullmatch(code) or type(expires) is not int or not now < expires <= now+310000 or lang not in MESSAGES:
        return None
    return code, lang

async def tourist_auth_start(update, context):
    chat = getattr(update, "effective_chat", None)
    user = getattr(update, "effective_user", None)
    msg = getattr(update, "message", None)
    cid = getattr(chat, "id", None)
    if (getattr(chat, "type", None) != "private" or type(cid) is not int
        or not 0 < cid <= 9999999999999999 or getattr(user, "id", None) != cid
        or getattr(user, "is_bot", True) is not False or getattr(msg, "chat_id", None) != cid):
        return
    args = getattr(context, "args", ())
    state = args[0][5:] if len(args) == 1 and args[0].startswith("auth_") else ""
    lang = getattr(user, "language_code", "") or ""
    lang = lang.split("-")[0] if lang.split("-")[0] in MESSAGES else "ru"
    secret = os.getenv("TELEGRAM_TOURIST_CALLBACK_SECRET", "")
    result = None
    if os.getenv("TELEGRAM_TOURIST_BOT_ENABLED") == "1" and STATE.fullmatch(state) and SECRET.fullmatch(secret):
        try:
            result = await asyncio.to_thread(get_code, state, cid, secret)
        except Exception:
            pass # Do not log secrets, identifiers, login codes, or challenge states.
    if result:
        code, lang = result
        await msg.reply_text(MESSAGES[lang].format(code=code), protect_content=True)
    else:
        await msg.reply_text(ERROR[lang], protect_content=True)
