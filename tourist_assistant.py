"""Read-only multilingual answers grounded in the public PILIGRIM MD website.

No credentials, customer data, generative API or arbitrary outbound destinations.
A query is processed locally; only fixed public resources are fetched.
"""
from dataclasses import dataclass
from datetime import date, timedelta, datetime
from html.parser import HTMLParser
import json
import math
import re
import unicodedata
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo

BASE = "https://piligrim-md.ratedabode64.chatgpt.site"
PHONE = "+373 62 110 100"
ASK_BUTTON = {
    "ru": "💬 Чат-бот: вопросы о поездках",
    "ro": "💬 Chatbot: întrebări despre excursii",
    "en": "🇬🇧 EN chat",
}
# Telegram clients may retain a previous keyboard after deployment.
ASK_BUTTON_ALIASES = {
    **{label: lang for lang, label in ASK_BUTTON.items()},
    "💬 Спросить PILIGRIM": "ru",
    "💬 Întreabă PILIGRIM": "ro",
    "💬 Ask PILIGRIM": "en",
}
INTRO = {
    "ru": "Здравствуйте! Это автоматический чат-бот PILIGRIM MD. Напишите название, город или дату конкретной поездки и задайте вопрос о цене, времени выезда, свободных местах, маршруте или правилах. Например: «Во сколько выезд в Яссы 2 января?» или «Сколько стоит поездка в Сороки?». Можно продолжать задавать вопросы о той же поездке. Отвечаю по актуальным данным сайта на русском, румынском и английском. Для личных вопросов: " + PHONE,
    "ro": "Bună ziua! Sunt chatbotul automat PILIGRIM MD. Scrieți denumirea, orașul sau data unei excursii și întrebați despre preț, ora plecării, locuri libere, traseu sau reguli. De exemplu: «La ce oră plecăm la Iași pe 2 ianuarie?» sau «Cât costă excursia la Soroca?». Puteți continua cu întrebări despre aceeași excursie. Răspund pe baza datelor actuale de pe site, în română, rusă sau engleză. Pentru întrebări personale: " + PHONE,
    "en": "Hello! I'm the automated PILIGRIM MD chatbot. Tell me the name, city or date of a particular trip and ask about the price, departure time, available seats, route or travel rules. For example: “What time do we leave for Iași on 2 January?” or “How much is the trip to Soroca?”. You can ask follow-up questions about the same trip. I use current website information and answer in English, Romanian or Russian. For personal questions: " + PHONE,
}
TEXT = {
    "ru": dict(found="По данным сайта PILIGRIM MD:", none="По этому запросу действующих поездок в каталоге не нашла. Уточните название, город или дату.", empty="Сейчас в каталоге нет предстоящих опубликованных поездок.", unknown="Я могу ответить только по опубликованным поездкам и правилам PILIGRIM MD. Уточните город, дату или вопрос о поездке. Для индивидуального ответа свяжитесь с организатором.", unavailable="Не удалось получить свежие данные сайта. Не буду угадывать. Попробуйте позже или позвоните организатору.", contact="Контакты PILIGRIM MD", catalog="Все поездки", more="Есть и другие совпадения — полный список на сайте.", date="Дата и время", price="Цена по каталогу", seats="Свободных мест", route="Маршрут", no_seats="Свободных мест нет. Уточните возможность записи в лист ожидания на сайте.", unknown_seats="Количество мест уточняйте у организатора", unknown_price="Цена уточняется", info="Подробности из карточки", missing_info="Подробности уточняйте у организатора", note="Наличие мест и цены могут меняться; проверьте карточку перед бронированием.", rules="Правила на сайте", private="Не могу проверить личную заявку, номер места, оплату, данные других туристов или изменить бронирование через этот чат. Откройте личный кабинет на сайте или свяжитесь с организатором.", greeting="Здравствуйте! Чем могу помочь? Напишите, куда или когда хотите поехать.", ru_missing="Описание на русском пока не опубликовано; уточните у организатора.", ro_missing="Описание на румынском пока не опубликовано; уточните у организатора.", en_missing="Описание на английском пока не опубликовано; уточните у организатора."),
    "ro": dict(found="Conform site-ului PILIGRIM MD:", none="Nu am găsit excursii active pentru această căutare. Precizați denumirea, orașul sau data.", empty="Momentan nu sunt excursii viitoare publicate în catalog.", unknown="Pot răspunde doar pe baza excursiilor publicate și a regulilor PILIGRIM MD. Precizați orașul, data sau întrebarea despre excursie. Pentru un răspuns individual, contactați organizatorul.", unavailable="Nu am reușit să obțin datele actuale de pe site. Nu voi ghici. Încercați mai târziu sau sunați organizatorul.", contact="Contacte PILIGRIM MD", catalog="Toate excursiile", more="Există și alte rezultate — vedeți lista completă pe site.", date="Data și ora", price="Prețul din catalog", seats="Locuri libere", route="Traseu", no_seats="Nu mai sunt locuri libere. Verificați lista de așteptare pe site.", unknown_seats="Verificați disponibilitatea cu organizatorul", unknown_price="Prețul trebuie confirmat", info="Detalii din oferta publicată", missing_info="Confirmați detaliile cu organizatorul", note="Locurile și prețurile se pot modifica; verificați oferta înainte de rezervare.", rules="Reguli pe site", private="Nu pot verifica o cerere personală, numărul locului, plata, datele altor turiști sau modifica rezervarea prin acest chat. Accesați contul personal de pe site ori contactați organizatorul.", greeting="Bună ziua! Cu ce vă pot ajuta? Scrieți unde sau când doriți să călătoriți.", ro_missing="Descrierea în română nu este încă publicată; contactați organizatorul."),
    "en": dict(found="According to the PILIGRIM MD website:", none="I couldn't find an active trip matching that request. Please specify the name, city or date.", empty="There are no published upcoming trips in the catalogue at the moment.", unknown="I can answer only from PILIGRIM MD’s published trips and travel rules. Please specify a city, date or trip question. Contact the organiser for individual advice.", unavailable="I couldn't retrieve fresh website data. I won't guess. Try again later or call the organiser.", contact="PILIGRIM MD contacts", catalog="All trips", more="More matches are available; see the full catalogue on the website.", date="Date and time", price="Catalogue price", seats="Available seats", route="Route", no_seats="No seats are currently available. Check the waiting list on the website.", unknown_seats="Check availability with the organiser", unknown_price="Price to be confirmed", info="Details from the published trip", missing_info="Confirm the details with the organiser", note="Availability and prices may change; check the trip page before booking.", rules="Travel rules on the website", private="I can't check a personal request, seat number, payment, other travellers’ details or change a booking in this chat. Open your account on the website or contact the organiser.", greeting="Hello! How can I help? Tell me where or when you'd like to travel.", en_missing="The English description is not yet published; contact the organiser."),
}


# Verified public navigation only; never reads a user's private account or token.
GUIDE = {
 "ru": {
  "install": "Откройте сайт PILIGRIM MD в браузере телефона и нажмите «Установка приложения». Там есть ссылка и QR-код. На телефоне подтвердите установку, если браузер её предложит. Это бесплатно.",
  "ticket": "Электронный билет доступен после подтверждения вашей поездки администрацией. Войдите в свой профиль PILIGRIM MD, откройте подтверждённую поездку и нажмите «Скачать билет PDF». Для поезда или самолёта при посадке также нужен билет перевозчика. Данные личной заявки в Telegram не запрашиваются.",
  "profile": "Откройте «Регистрация / Мой профиль», войдите через ChatGPT, заполните профиль и дождитесь подтверждения. Затем выберите поездку и отправьте заявку. Статус заявки проверяйте в личном кабинете."
 },
 "ro": {
  "install": "Deschideți site-ul PILIGRIM MD în browserul telefonului și apăsați «Instalare aplicație». Veți găsi linkul și codul QR. Confirmați instalarea dacă browserul o oferă. Instalarea este gratuită.",
  "ticket": "Biletul electronic este disponibil după confirmarea excursiei de către administrație. Intrați în profilul PILIGRIM MD, deschideți excursia confirmată și apăsați «Descarcă biletul PDF». Pentru tren sau avion este necesar și biletul operatorului la îmbarcare. Nu transmiteți datele cererii personale în chat.",
  "profile": "Deschideți «Înregistrare / Profilul meu», autentificați-vă prin ChatGPT, completați profilul și așteptați confirmarea. Apoi alegeți excursia și trimiteți cererea. Verificați starea cererii în contul personal."
 },
 "en": {
  "install": "Open the PILIGRIM MD website in your phone browser and tap “Install app”. The page has a link and QR code. Confirm installation if your browser offers it. Installation is free.",
  "ticket": "Your electronic ticket is available after the administrator confirms your trip. Sign in to your PILIGRIM MD profile, open the confirmed trip, and select “Download PDF ticket”. A carrier-issued ticket is also required when boarding a train or plane. Do not send private booking details in Telegram.",
  "profile": "Open “Register / My profile”, sign in with ChatGPT, complete your profile, and wait for approval. Then choose a trip and submit your request. Check the request status in your personal account."
 }
}



def normalized(value):
    return "".join("".join(d for d in unicodedata.normalize("NFKD", c) if not unicodedata.combining(d)) if "LATIN" in unicodedata.name(c, "") else c for c in str(value or "").lower()).replace("ё", "е")


def words(value):
    return re.findall(r"[a-zа-яіїє]+", normalized(value))


def has(text, *patterns):
    return any(re.search(p, text) for p in patterns)


def language(question, fallback="ru"):
    q = normalized(question)
    if re.search("[а-яіїє]", q):
        return "ru"
    if re.search("[ăâîșşțţ]", question.lower()) or has(q, r"\b(cand|unde|cat|cate|costa|pret|plecare|excursii|excursie|locuri|rezervare|cum|care|maine|buna|bilet|multumesc|astazi)\b"):
        return "ro"
    if has(q, r"\b(what|when|where|how|much|cost|price|trip|trips|tour|tours|seats|available|please|hello|hi|thanks|booking|book|install|installation|application|app|download|ticket|deposit|advance|tomorrow|today|next|weekend|english|can|is|are|travel|do|does)\b"):
        return "en"
    return fallback if fallback in TEXT else "ru"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def public_resource(path):
    # Fixed endpoints only. No query text, cookies, customer/account IDs or credentials.
    if path not in ("/api/trips", "/rules?lang=ru", "/rules?lang=ro", "/rules?lang=en"):
        raise ValueError("Unknown public resource")
    request = Request(BASE + path, headers={"User-Agent": "PiligrimPublicAssistant/1.0", "Accept": "application/json,text/html"})
    with build_opener(NoRedirect()).open(request, timeout=8) as r:
        data = r.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("Public response too large")
        return data.decode("utf-8")


def current_trips():
    rows = json.loads(public_resource("/api/trips"))
    if not isinstance(rows, list):
        raise ValueError("Invalid catalogue")
    return rows


class RuleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tag = None
        self.buffer = []
        self.sections = []
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "p"):
            self.tag, self.buffer = tag, []

    def handle_data(self, data):
        if self.tag:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag != self.tag:
            return
        value = "".join(self.buffer).strip()
        if tag in ("h1", "h2"):
            self.heading = value
        elif self.heading and value:
            self.sections.append((self.heading, value))
            self.heading = None
        self.tag, self.buffer = None, []


def current_rules(lang):
    parser = RuleParser()
    parser.feed(public_resource("/rules?lang=" + lang))
    if len(parser.sections) < 10:
        raise ValueError("Incomplete travel rules")
    return parser.sections


# Match the same public date and publication constraints as the site.
def upcoming(rows, today):
    clean = []
    for r in rows:
        if not isinstance(r, dict) or type(r.get("id")) is not int:
            continue
        if r.get("is_published") is False:
            continue
        if has(normalized(r.get("country")), r"укра[иї]н", r"ucrain", r"ukrain", r"^ua$", r"^ukr$"):
            continue
        try:
            d = date.fromisoformat(r.get("departure_date", ""))
        except (ValueError, TypeError):
            continue
        if d >= today:
            clean.append(r)
    return sorted(clean, key=lambda t: (t["departure_date"], str(t.get("departure_time") or "")))


# Aliases handle transliterated city names and usual Russian inflection.
ALIASES = (
    (r"\b(ясс[а-я]*|iasi|jassy)\b", "aliasiasi"),
    (r"\b(сорок[а-я]*|soroca)\b", "aliassoroca"),
    (r"\b(кишин[её][а-я]*|chisinau|kishinev)\b", "aliaschisinau"),
    (r"\b(бендер[а-я]*|bender[a-z]*|tighina)\b", "aliasbender"),
    (r"\b(тираспол[а-я]*|tiraspol)\b", "aliastiraspol"),
    (r"\b(приднестров[а-я]*|transnistr[a-z]*)\b", "aliastrans"),
    (r"\b(молдов[а-я]*|moldov[a-z]*)\b", "aliasmoldova"),
    (r"\b(румын[а-я]*|roman[a-z]*)\b", "aliasromania"),
    (r"\b(бухарест[а-я]*|bucuresti|bucharest)\b", "aliasbucharest"),
    (r"\b(брашов[а-я]*|brasov)\b", "aliasbrasov"),
    (r"\b(белград[а-я]*|belgrad[a-z]*)\b", "aliasbelgrade"),
    (r"\b(серби[а-я]*|serbi[a-z]*)\b", "aliasserbia"),
    (r"\b(одесс[а-я]*|odes[a-z]*)\b", "aliasodesa"),
    (r"\b(орге[её][а-я]*|orhei)\b", "aliasorhei"),
    (r"\b(криков[а-я]*|cricova)\b", "aliascricova"),
)
MONTHS = (
    r"январ[а-я]*|ianuarie|january|jan", r"феврал[а-я]*|februarie|february|feb",
    r"март[а-я]*|martie|march|mar", r"апрел[а-я]*|aprilie|april|apr",
    r"ма[йяе]|mai|may", r"июн[а-я]*|iunie|june|jun", r"июл[а-я]*|iulie|july|jul",
    r"август[а-я]*|august|aug", r"сентябр[а-я]*|septembrie|september|sep",
    r"октябр[а-я]*|octombrie|october|oct", r"ноябр[а-я]*|noiembrie|november|nov",
    r"декабр[а-я]*|decembrie|december|dec",
)
CATALOG = r"поезд|экскурс|тур[а-я]*|путешеств|excurs|calatori|trip|tour|travel|catalog"
DETAIL = r"скид[а-я]*|reducere|discount|цен[а-я]*|сто[и́]т|стоимост|сколько|прайс|cost|price|pret|cat costa|locuri|places|seat[s]?|мест[а-я]*|свободн|available|disponibil|отправлен|выезд|выезжа|врем[а-я]*|departure|plecar|ora|час[а-я]*|когда|cand|when|program|программ|маршрут|route|traseu|описан|include|входит|включ|inclus|встреч|сбор|meeting|intaln|транспорт|transport|автобус|поездом|самолет|train|plane|coach|bus|autocar|microbuz|avion|tren|отел|hotel|cazare|гостиниц"
STOP = set("""
а и в во на по к из за до о об для от с со у ли же или но я мы вы мне нам меня моих этот эта эти
здравствуйте добрый день пожалуйста спасибо привет подскажите скажите расскажите есть будут будет ближайшая ближайшие следующий следующая следующие какие какой куда где можно хочу хотим интересует узнать показать покажи сколько когда как что какая какой какие сколько человек туристов места место мест свободных свободно осталось отправление отправления отправляется выезд выезжает время дата даты числа число поездки поездку поездка поездок экскурсии экскурсия экскурсию экскурсионные тур туры тура путешествие стоимость стоит цена цены программа маршрут остановки входит включено включены билет билеты скидка скидки дешевые недорогие
buna ziua salut va rog multumesc ce cat cate cand unde cum este sunt exista aveti as vrea doresc stiu pot daca despre si sau cu pe la in din de pentru un o unei se unei mai urmatoare urmatorul urmatoarele urmator apropiate excursie excursii tur tururi calatorie plecare plecarea data ora pret pretul costa cost costul loc locuri libere disponibile disponibil sunt traseu program include inclus tren avion autocar microbuz bilet bilete rezervare reducere
a an the and or to from in on at of for about my me i we you your it is are can could would please show tell know want what which where when how much many do does have has available availability next upcoming nearest trip trips tour tours travel time date dates price prices cost costs seats seat places place departure leaving leave schedule route itinerary program included include booking book ticket tickets train plane bus coach flight cheap weekend
сегодня завтра послезавтра выходные субботу воскресенье суббота воскресенье сегодняшие эту ближайшие следующую следующий this next today tomorrow weekend saturday sunday astazi azi maine poimaine sambata duminica weekend luna month месяц
""".split())
STOP_RE = re.compile(r"^(?:" + DETAIL + "|" + CATALOG + r")$")
for m in MONTHS:
    STOP_RE = re.compile(STOP_RE.pattern[:-2] + "|" + m + ")$")

def canonical(value):
    q = normalized(value)
    for pat, replacement in ALIASES:
        q = re.sub(pat, replacement, q)
    return q


def terms(question):
    return [w for w in words(canonical(question)) if len(w) >= 3 and w not in STOP and not STOP_RE.fullmatch(w)]


def date_filter(q, today):
    if has(q, r"послезавтра", r"\bpoimaine\b", r"day after tomorrow"):
        return {today + timedelta(days=2)}, None
    if has(q, r"\bзавтра\b", r"\bmaine\b", r"\btomorrow\b"):
        return {today + timedelta(days=1)}, None
    if has(q, r"\bсегодня\b", r"\b(azi|astazi|today)\b"):
        return {today}, None
    if has(q, r"выходн", r"weekend", r"\b(sambat[aa]|суббот[а-я]*|saturday|duminica|воскресень[а-я]*|sunday)\b"):
        saturday = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 6 and not has(q, r"следующ", r"next", r"urmator"):
            saturday = today - timedelta(days=1)
        if has(q, r"следующ", r"\bnext\b", r"urmator") and today.weekday() < 5:
            saturday += timedelta(days=7)
        if has(q, r"суббот", r"sambata", r"saturday"):
            return {saturday}, None
        if has(q, r"воскресень", r"duminica", r"sunday"):
            return {saturday + timedelta(days=1)}, None
        return {saturday, saturday + timedelta(days=1)}, None
    explicit = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", q)
    if explicit:
        y, m, d = map(int, explicit.groups())
    else:
        explicit = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](20\d{2}|\d{2}))?\b", q)
        if explicit:
            d, m, y = explicit.groups()
            d, m, y = int(d), int(m), int(y) if y else None
            if y and y < 100:
                y += 2000
        else:
            for m, pat in enumerate(MONTHS, 1):
                day_first = re.search(r"\b(\d{1,2})\s+(?:" + pat + r")(?:\s+(20\d{2}))?\b", q)
                month_first = re.search(r"\b(?:" + pat + r")\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d{2}))?\b", q)
                match = day_first or month_first
                if match:
                    d = int(match.group(1))
                    y = int(match.group(2)) if match.group(2) else None
                    break
                if re.search(r"\b(?:" + pat + r")\b", q):
                    return None, (m, None)
            else:
                return None, None
    try:
        chosen = date(y or today.year, m, d)
        if not y and chosen < today:
            chosen = date(today.year + 1, m, d)
        return {chosen}, None
    except ValueError:
        return set(), None


def trip_name(t, lang):
    ext = t.get("extra") or {}
    return str((ext.get("title_en") if lang == "en" else t.get("title_" + lang)) or t.get("title_ru") or t.get("title_ro") or "PILIGRIM MD")[:350]


def description(t, lang):
    ext = t.get("extra") or {}
    value = ext.get("description_en") if lang == "en" else t.get("description_" + lang)
    return str(value or "").strip()


def contact(lang):
    labels = TEXT[lang]
    return f"{labels['contact']}: {PHONE}\n{BASE}/?lang={lang}#contacts"


def trip_card(t, lang, question=""):
    labels = TEXT[lang]
    ext = t.get("extra") or {}
    result = [f"✈️ {trip_name(t,lang)}", f"📅 {labels['date']}: {date.fromisoformat(t['departure_date']).strftime('%d.%m.%Y')}" + (" · " + str(t.get("departure_time"))[:5] if t.get("departure_time") else "")]
    price, currency = t.get("price"), t.get("currency")
    if type(price) in (int, float) and math.isfinite(price) and price >= 0 and currency in ("MDL", "RON", "USD", "EUR"):
        result.append(f"💰 {labels['price']}: {price:g} {currency}")
        before = ext.get("before")
        if type(before) in (int, float) and math.isfinite(before) and before > price:
            old_label = {"ru":"Обычная цена","ro":"Preț obișnuit","en":"Regular price"}[lang]
            result.append(f"{old_label}: {before:g} {currency}")
    else:
        result.append(labels["unknown_price"])
    seats = t.get("available_seats")
    if type(seats) is int and seats >= 0:
        result.append(f"👥 {labels['seats']}: {seats}" + (" · " + labels["no_seats"] if seats == 0 else ""))
    else:
        result.append(labels["unknown_seats"])
    route = (ext.get("route_en") if lang == "en" else None) or t.get("route")
    if route:
        result.append(f"🗺 {labels['route']}: {str(route)[:220]}")
    vehicles = {"bus": ("Автобус","Autocar","Coach"), "mini": ("Микроавтобус","Microbuz","Minibus"), "train": ("Поезд","Tren","Train"), "plane": ("Самолёт","Avion","Flight")}
    if ext.get("vehicle") in vehicles:
        result.append(vehicles[ext["vehicle"]][("ru","ro","en").index(lang)])
    if question:
        desc = description(t, lang)
        if desc:
            # Prefer the relevant published paragraphs when the question is specific.
            selectors = (
                (r"входит|включ|include|inclus|includ|стоимост", r"стоимост|цена|входит|включ|include|inclus|pret|cost"),
                (r"встреч|сбор|meeting|intaln|откуда|pickup", r"выезд|отправ|сбор|встреч|departure|meeting|leave|plecar|intaln"),
                (r"отел|hotel|cazare|гостиниц", r"отел|hotel|cazare|гостиниц|размещен|accommodation"),
            )
            for query_pat, source_pat in selectors:
                if has(question, query_pat):
                    lines = [line.strip() for line in desc.splitlines() if line.strip() and has(normalized(line), source_pat)]
                    if lines:
                        desc = "\n".join(lines)
                    break
            # Direct readers to our site rather than echoing links from descriptions.
            desc = re.sub(r"https?://\S+", "", desc).strip()
            if len(desc) > 1150:
                desc = desc[:1150].rsplit(" ",1)[0] + "…"
            result.append(f"{labels['info']}:\n{desc}")
        else:
            result.append(labels.get(lang + "_missing", labels["missing_info"]))
    result.append(f"{BASE}/?trip={t['id']}&lang={lang}")
    return "\n".join(result)


@dataclass
class Answer:
    text: str
    trip_ids: tuple = ()


def answer(question, lang="ru", prior_ids=(), today=None, trips_loader=current_trips, rules_loader=current_rules):
    today = today or datetime.now(ZoneInfo("Europe/Chisinau")).date()
    lang = language(question, lang)
    labels = TEXT[lang]
    q = normalized(question)
    suffix = f"\n\n{contact(lang)}"
    if len(question) > 600:
        return Answer(labels["unknown"] + suffix)
    # Individual or confidential data never handled by the public assistant.
    if has(q, r"\b(парол[а-я]*|токен[а-я]*|secret|password|token|api key|админ[а-я]*|admin[istra-z]*|date personale|personal data|паспортн[а-я]*|список туристов|список пассажиров)\b",
           r"(мои|моих|моя|мою|моей|мой|наши|наша|нашу|наш|my|mea|meu|mele)\s+(брон[а-я]*|заявк[а-я]*|мест[а-я]*|оплат[а-я]*|booking|reservation|seat|payment|rezervare|cerere|loc|plata)",
           r"(номер моего места|мой номер места|seat number|numarul locului)"):
        return Answer(labels["private"] + f"\n\n{BASE}/?profile=1&lang={lang}" + suffix)
    if has(q, r"^(спасибо|благодарю|thanks|thank you|multumesc|mersi)[!. ]*$"):
        return Answer({"ru":"Пожалуйста! Обращайтесь.","ro":"Cu plăcere!","en":"You're welcome!"}[lang])
    if has(q, r"\b(контакт[а-я]*|телефон[а-я]*|позвонить|номер телефона|contacte?|phone|telefon|suna|whatsapp|viber|telegram|instagram|facebook)\b"):
        return Answer(contact(lang))
    if has(q, r"^(привет|здравствуй[а-я]*|добрый (день|вечер)|hello|hi|salut|buna( ziua)?)[!. ]*$"):
        return Answer(labels["greeting"])
    # General navigation guidance (no personal data access).
    if has(q, r"(установ[а-я]*|скача[а-я]*|загруз[а-я]*).*приложен|приложен[а-я]*.*(установ|ссылк|qr)|\binstall[a-z]*.*\b(app|application)\b|\b(app|application)\b.*install|\b(instal[a-z]*|descarc[a-z]*).*aplicati|aplicati.*instal"):
        return Answer(GUIDE[lang]["install"] + f"\n\n{BASE}/?install=1&lang={lang}" + suffix)
    if has(q, r"(электронн[а-я]*|скача[а-я]*|получи[а-я]*|pdf).*билет|билет[а-я]*.*(pdf|скача|электрон|где)|\b(electronic|pdf|download|find|save).*ticket|ticket.*\b(pdf|download|electronic)\b|\bbilet[a-z]*.*(electronic|pdf|descarc)|\b(electronic|pdf|descarc[a-z]*).*bilet"):
        return Answer(GUIDE[lang]["ticket"] + f"\n\n{BASE}/?profile=1&lang={lang}" + suffix)
    # Use current site rules, not separate legal interpretations.
    category = None
    if has(q, r"отмен[а-я]*|возврат[а-я]*|верн[а-я]*.*деньг|аннулир|cancel|refund|anular|ramburs|restitui"):
        category = (7, 8, 9)
    elif has(q, r"выбрат[а-я]* место|назнача[а-я]* мест|как.*назнач[а-я]*.*мест[а-я]*|как.*выб[а-я]*.*мест[а-я]*|измен[а-я]*.*мест[а-я]*|помен[а-я]*.*мест[а-я]*|seat assignment|choose.*seat|chang[eing]+.*seat|aleg.*loc|atribu.*loc|schimb.*loc"):
        category = (6,)
    elif has(q, r"зарегистр|регистрац|заброниров|брониров|как.*заявк|register|registration|how.*book|rezerva|inregistr|cerere"):
        category = (1,)
    elif has(q, r"паспорт|документ[а-я]*|границ|виз[а-я]*|passport|document|border|visa|frontier|viza|acte"):
        category = (3,)
    elif has(q, r"правил[а-я]*|условия|права турист|rules|terms|reguli|conditii|drepturi"):
        category = (0, 2, 10)
    elif has(q, r"оплат[а-я]*|предоплат|аванс|задаток|взнос|deposit|payment|pay\b|plata|achit|avans|acont"):
        category = (1, 2)
    if category:
        try:
            sections = rules_loader(lang)
            lines = [sections[i][0] + "\n" + sections[i][1] for i in category]
            navigation = ("\n\n" + GUIDE[lang]["profile"] + f"\n{BASE}/?profile=1&lang={lang}") if category == (1,) else ""
            return Answer(("\n\n".join(lines))[:2800] + f"\n\n{labels['rules']}: {BASE}/rules?lang={lang}" + navigation + suffix)
        except Exception:
            return Answer(labels["unavailable"]+f"\n{labels['rules']}: {BASE}/rules?lang={lang}"+suffix)

    try:
        active = upcoming(trips_loader(), today)
    except Exception:
        return Answer(labels["unavailable"] + suffix)
    if not active:
        return Answer(labels["empty"] + suffix)
    dates, month = date_filter(q, today)
    if dates is not None:
        active = [r for r in active if date.fromisoformat(r["departure_date"]) in dates]
    if month:
        active = [r for r in active if date.fromisoformat(r["departure_date"]).month == month[0]]
    keywords = terms(question)
    search = [w for w in keywords if len(w) >= 3]
    detail = has(q, DETAIL)
    is_listing = has(q, CATALOG, DETAIL) or dates is not None or month is not None
    if search:
        ranked=[]
        for row in active:
            ext=row.get("extra") or {}
            names=canonical(" ".join(str(x or "") for x in [row.get("title_ru"),row.get("title_ro"),ext.get("title_en"),row.get("country"),row.get("route"),ext.get("route_en")]))
            stops=canonical(ext.get("stops"))
            desc=canonical(" ".join(description(row,l) for l in TEXT))
            score=0
            for w in search:
                # Exact or stem-like prefix, but only ever match public text.
                root=w if w.startswith("alias") else (w[:-2] if len(w)>=6 and re.search("[а-я]",w) else w)
                if re.search(r"\b"+re.escape(root)+r"[a-zа-я]*\b",names):
                    score+=8
                elif re.search(r"\b"+re.escape(root)+r"[a-zа-я]*\b",stops):
                    score+=3
                elif len(root)>=4 and re.search(r"\b"+re.escape(root)+r"[a-zа-я]*\b",desc):
                    score+=1
            if score:
                ranked.append((score,row))
        if ranked:
            top=max(x[0] for x in ranked)
            # A name/route match takes precedence over incidental description matches.
            active=[r for score,r in ranked if score>=max(1,top-2)]
            active.sort(key=lambda r: (r["departure_date"],str(r.get("departure_time") or "")))
        else:
            return Answer(labels["none"] + suffix if is_listing else labels["unknown"]+suffix)
    elif detail and prior_ids and dates is None and month is None and not has(q, r"все|любые|all|toate|люб[а-я]*|какие.*поезд"):
        matches=[r for r in active if r["id"] in prior_ids]
        if matches:
            active=matches
    elif not is_listing:
        return Answer(labels["unknown"] + suffix)

    if has(q, r"скид[а-я]*|reducere|discount") and not search:
        active=[r for r in active if type((r.get("extra") or {}).get("before")) in (int,float) and type(r.get("price")) in (int,float) and (r.get("extra") or {})["before"] > r["price"]]
        if not active:
            return Answer({"ru":"Сейчас специальных цен в опубликованном каталоге не найдено. Персональные скидки уточняйте у организатора.","ro":"Momentan nu am găsit oferte cu preț redus în catalog. Pentru reduceri personale, contactați organizatorul.","en":"I found no reduced prices in the published catalogue at the moment. Ask the organiser about personal discounts."}[lang]+suffix)
    if not active:
        return Answer(labels["none"] + suffix)
    if has(q,r"следующ[а-я]*|ближайш[а-я]*|\bnext\b|urmator") and not has(q,r"какие|which trips|toate|all"):
        first_day=active[0]["departure_date"]
        active=[r for r in active if r["departure_date"]==first_day]
    show_detail = has(q, r"программ|описан|входит|включ|program|include|inclus|itinerary|встреч|сбор|meeting|intaln|откуда|pickup|отел|hotel|cazare|гостиниц")
    count = 2 if show_detail else 5
    blocks=[]
    ids=[]
    for row in active[:count]:
        block=trip_card(row,lang,q if show_detail else '')
        if sum(len(b)+2 for b in blocks)+len(block)>3000:
            break
        blocks.append(block)
        ids.append(row["id"])
    if not blocks:
        return Answer(labels["unknown"] + suffix)
    text = labels["found"] + "\n\n" + "\n\n".join(blocks)
    if len(active)>len(blocks):
        text += "\n\n" + labels["more"]
    text += "\n\n" + labels["note"] + f"\n{labels['catalog']}: {BASE}/?lang={lang}#catalog"
    return Answer(text,tuple(ids))
